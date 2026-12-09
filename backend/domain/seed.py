"""Install Qingwu's school schedules and synthetic prior-day listening witnesses."""
from datetime import date, timedelta


def seed(conn):
    conn.execute(
        "INSERT INTO school_campuses(code,school_name) VALUES ('QW-EAST','青梧学校东校区') ON CONFLICT(code) DO NOTHING",
    )
    with conn.cursor() as cursor:
        for kind, schedule, shift in (("regular", "QW-STD", 0), ("short", "QW-SHORT", 20)):
            cursor.execute(
                """
                INSERT INTO bell_timetables(code,campus,day_kind,cabinet_ref) VALUES(%s,'QW-EAST',%s,%s)
                ON CONFLICT(code) DO NOTHING
                """, (schedule, kind, f"PRINT-{schedule}"),
            )
            slots = (("FIRST",480,"class_start"),("BREAK",520,"break_start"),("RETURN",540,"class_start"),
                     ("FINISH",680 - shift,"dismissal"))
            cursor.executemany(
                """
                INSERT INTO bell_slots(timetable,slot,scheduled_minute,purpose) VALUES(%s,%s,%s,%s)
                ON CONFLICT(timetable,slot) DO NOTHING
                """, [(schedule, *row) for row in slots],
            )
            for index in range(14):
                day = f"{schedule}-H{index:02}"
                held = date(2026, 10, 1) + timedelta(days=2 * index + int(kind == "short"))
                cursor.execute(
                    """
                    INSERT INTO bell_days(code,timetable,held_on,historical) VALUES(%s,%s,%s,true)
                    ON CONFLICT(code) DO NOTHING
                    """, (day, schedule, held),
                )
                cursor.executemany(
                    """
                    INSERT INTO bell_observations(day_code,slot,heard,witness_ref,heard_by)
                    VALUES(%s,%s,%s,%s,'operator') ON CONFLICT(witness_ref) DO NOTHING
                    """,
                    [(day, slot, ("late" if idx == 1 and index in (2, 7) else "ring"), f"{day}-{slot}")
                     for idx, (slot, _, _) in enumerate(slots)],
                )
