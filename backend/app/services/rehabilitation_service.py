from collections.abc import Mapping


def is_ready_for_work_queue(report: Mapping[str, object]) -> bool:
    return bool(report["hasEngineerReport"]) and bool(report["eligibilityChecked"])


# "ניתן להתחיל שיקום" = "ממתין בתור לעבודה" + קיימות תמונות נזק
def is_rehabilitation_ready(report: Mapping[str, object]) -> bool:
    return bool(report["hasDamagePhotos"]) and is_ready_for_work_queue(report)
