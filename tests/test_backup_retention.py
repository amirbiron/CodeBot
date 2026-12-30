"""מה מסירים מרשימת גיבויים (``services/backup_retention.py``), והגיבוי לדיסק שמשתמש בה.

גיבוי מוסר רק כשהוא גם מעבר ל-``keep`` החדשים וגם ישן מ-``retention_days`` ימים. הטבלה של התדירויות היא ההחלטה שהמדיניות נכתבה לפיה, ולכן היא נבדקת כהרצה של שנה שלמה ולא כחישוב.
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from services.backup_retention import KEEP_MAX, KEEP_MIN, backups_to_remove, is_valid_keep, rank_backups, stored_keep

NOW = datetime(2026, 12, 30, 6, 0, tzinfo=timezone.utc)


def _aged(*days):
    """גיבויים לפי גיל בימים; המזהה הוא הגיל."""
    return [(age, NOW - timedelta(days=age)) for age in days]


def _removed(items, keep=10, days=30):
    return backups_to_remove(items, keep=keep, retention_days=days, now=NOW)


def test_fewer_backups_than_the_minimum_all_stay_however_old():
    assert _removed(_aged(100, 200, 300)) == []


def test_more_than_the_minimum_all_stay_while_they_are_recent():
    assert _removed(_aged(*range(29))) == []


def test_only_backups_that_are_both_beyond_the_minimum_and_old_go():
    # 12 גיבויים: שני האחרונים מעבר ל-10, ורק אחד מהם גם עבר 30 יום
    ages = [*range(10), 20, 45]
    assert _removed(_aged(*ages)) == [45]


def test_when_everything_is_old_exactly_the_minimum_stays():
    items = _aged(*range(100, 125))
    gone = _removed(items, keep=10)
    assert [age for age, _ in items if age not in gone] == list(range(100, 110))
    assert gone == list(range(110, 125)), "מהחדש לישן"


def test_the_order_of_the_input_does_not_matter():
    ages = [45, 3, 60, 0, 1, 2]
    assert _removed(_aged(*ages), keep=3) == [45, 60]


def test_a_backup_exactly_on_the_boundary_is_not_old_yet():
    boundary = NOW - timedelta(days=30)
    items = [*_aged(0, 1, 2), ("on", boundary), ("past", boundary - timedelta(seconds=1))]
    assert _removed(items, keep=3) == ["past"]


@pytest.mark.parametrize("keep", range(KEEP_MIN, KEEP_MAX + 1))
def test_the_rank_and_age_of_each_backup_say_exactly_what_the_policy_removes(keep):
    """הכרטיס בהגדרות מקבל את הדירוג ולא את ההחלטה, כדי להגיב לבורר בלי לחזור לשרת. שני הצדדים חייבים להסכים בכל בחירה."""
    items = _aged(*range(0, 120, 3))
    ranked = rank_backups(items, retention_days=30, now=NOW)
    assert [b.id for b in ranked if b.expired and keep < b.rank] == _removed(items, keep=keep)


@pytest.mark.parametrize(
    ("every_days", "at_least", "at_most", "days_back"),
    [(1, 30, 32, 30), (3, 10, 12, 27), (7, 10, 10, 60), (14, 10, 10, 120), (30, 10, 10, 270)],
    ids=["daily", "every3", "weekly", "biweekly", "monthly"],
)
def test_two_years_of_backups_leave_what_the_schedule_table_promises(every_days, at_least, at_most, days_back):
    """שנתיים של גיבויים עם ``keep=10``, וניקוי אחרי כל אחד — כמו שזה רץ."""
    stored = {}
    at = NOW
    for n in range(730 // every_days):
        at = NOW + timedelta(days=every_days * n)
        stored[n] = at
        for gone in backups_to_remove(stored.items(), keep=10, retention_days=30, now=at):
            del stored[gone]
    assert at_least <= len(stored) <= at_most
    assert (at - min(stored.values())).days >= days_back


@pytest.mark.parametrize("value", ["12", 0, -5, True, False, None, 2, 31, 12.0, [12], {"n": 12}])
def test_a_stored_minimum_that_is_not_a_whole_number_in_range_reads_as_the_default(value):
    assert not is_valid_keep(value)
    assert stored_keep(value, default=10) == 10


def test_a_valid_minimum_is_kept_and_a_default_outside_the_range_is_brought_into_it():
    assert [stored_keep(n, default=10) for n in (KEEP_MIN, 12, KEEP_MAX)] == [KEEP_MIN, 12, KEEP_MAX]
    # ברירת המחדל מגיעה ממשתנה סביבה: 0 היה משאיר רק את 30 הימים האחרונים
    assert stored_keep(None, default=0) == KEEP_MIN
    assert stored_keep(None, default=500) == KEEP_MAX


def test_the_policy_module_does_not_pull_in_the_webapp():
    """הבוט אמור להשתמש בה, והוובאפ מריץ עבודה בזמן ייבוא."""
    code = "import sys, services.backup_retention; print([m for m in sys.modules if m == 'webapp' or m.startswith('webapp.')])"
    out = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=60, check=True)
    assert out.stdout.strip() == "[]"


# --- הדיסק ---


@pytest.fixture
def disk(tmp_path, monkeypatch):
    import webapp.backup_scheduler as bs

    monkeypatch.setattr(bs, "_now_utc", lambda: NOW)
    monkeypatch.setattr(bs, "DISK_BACKUP_RETENTION_DAYS", 30)
    monkeypatch.setattr(bs, "DISK_BACKUP_MAX_PER_USER", 10)

    def _write(age_days, user=7, name=None):
        path = tmp_path / (name or f"webapp_backup_{user}_{age_days:04d}.zip")
        path.write_bytes(b"PK")
        stamp = (NOW - timedelta(days=age_days)).timestamp()
        os.utime(path, (stamp, stamp))
        return path

    return bs, tmp_path, _write


def test_the_disk_keeps_the_newest_ten_and_everything_from_the_last_month(disk):
    bs, folder, write = disk
    for age in (*range(8), 12, 25, 29, 31, 40, 90):
        write(age)

    bs._cleanup_disk_backups(7, folder)

    left = sorted(int(p.stem.rsplit("_", 1)[1]) for p in folder.iterdir())
    # 14 גיבויים: 10 החדשים, ואחריהם 29 (עוד לא עבר חודש). 31, 40 ו-90 הם גם מעבר ל-10 וגם ישנים
    assert left == [0, 1, 2, 3, 4, 5, 6, 7, 12, 25, 29]


def test_the_disk_cleanup_never_touches_another_user_or_another_file(disk):
    bs, folder, write = disk
    for age in range(100, 115):
        write(age)
    others = [write(500, user=8), write(500, user=77), write(500, name="notes.zip")]

    bs._cleanup_disk_backups(7, folder)

    assert all(p.exists() for p in others)
    assert len(list(folder.glob("webapp_backup_7_*.zip"))) == 10


def test_one_file_that_cannot_be_deleted_does_not_stop_the_rest(disk, monkeypatch):
    bs, folder, write = disk
    for age in range(100, 113):
        write(age)
    stuck = folder / "webapp_backup_7_0111.zip"
    real_unlink = Path.unlink

    def _unlink(self, *a, **k):
        if self == stuck:
            raise PermissionError("busy")
        return real_unlink(self, *a, **k)

    monkeypatch.setattr(Path, "unlink", _unlink)
    bs._cleanup_disk_backups(7, folder)

    assert stuck.exists()
    assert not (folder / "webapp_backup_7_0110.zip").exists() and not (folder / "webapp_backup_7_0112.zip").exists()
