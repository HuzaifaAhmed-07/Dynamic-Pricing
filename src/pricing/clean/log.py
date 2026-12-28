"""Record what every cleaning step did, so that no row disappears silently."""

import pandas as pd

STEP_COLUMNS = ["source", "step", "rows_in", "changed", "removed", "rows_out", "reason"]
CORRECTION_COLUMNS = ["step", "file", "line", "field", "old", "new", "reason"]


class CleaningLog:
    """Collects one entry per step and reason, and every single corrected value."""

    def __init__(self) -> None:
        self.steps: list[tuple] = []
        self.parts: list[pd.DataFrame] = []
        self.titles: list[pd.DataFrame] = []

    def note(
        self, source: str, step: str, rows_in: int, reason: str, changed: int = 0, removed: int = 0
    ) -> None:
        self.steps.append(
            (source, step, rows_in, int(changed), int(removed), rows_in - int(removed), reason)
        )

    def drop(
        self, table: pd.DataFrame, bad: pd.Series, source: str, step: str, reason: str
    ) -> pd.DataFrame:
        """Remove the rows marked in `bad` and log how many."""
        self.note(source, step, len(table), reason, removed=bad.sum())
        return table[~bad].reset_index(drop=True)

    def correct(
        self, table: pd.DataFrame, rows: pd.Series, field: str, new: pd.Series, step: str,
        reason: str,
    ) -> pd.DataFrame:  # fmt: skip
        """Replace `field` on the marked rows, keeping the old and new values."""
        old = table.loc[rows, field]
        self.parts.append(
            pd.DataFrame(
                {
                    "step": step,
                    "file": table.loc[rows, "file"],
                    "line": table.loc[rows, "line"],
                    "field": field,
                    "old": old.astype(str).str.removesuffix(".0"),
                    "new": new[rows].astype(str).str.removesuffix(".0"),
                    "reason": reason,
                }
            )
        )
        self.note("pos", step, len(table), reason, changed=rows.sum())
        return table.assign(**{field: table[field].where(~rows, new)})

    def uncertain(self, source: str, titles: pd.Series, found: pd.DataFrame) -> None:
        """Remember the titles without a sure product, and how many rows carry each of them."""
        lost = found[found["sku"].isna()].rename_axis("name").reset_index()
        lost["rows"] = lost["name"].map(titles.value_counts()).fillna(0).astype(int)
        lost = lost[lost["rows"] > 0]
        self.titles.append(lost.assign(source=source, match_method="uncertain title"))

    def step_table(self) -> pd.DataFrame:
        return pd.DataFrame(self.steps, columns=STEP_COLUMNS)

    def corrections(self) -> pd.DataFrame:
        if not self.parts:
            return pd.DataFrame(columns=CORRECTION_COLUMNS)
        return pd.concat(self.parts, ignore_index=True)[CORRECTION_COLUMNS]
