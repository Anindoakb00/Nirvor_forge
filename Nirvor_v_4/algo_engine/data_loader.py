"""Schema-checked CSV loading for the algo engine's reference data.

Every clinical or domain fact the engine uses lives in ``algo_engine/data/*.csv``.
This module is the only place that reads those files. It never raises: a missing
file, a missing required column or a bad row becomes an entry in a status report
(served by ``GET /api/algo/health``), and the caller gets the rows that did load.

Schema terms:
    required  columns that must exist for the table to load at all
    optional  columns the engine can use; a missing optional column, or blank
              cells in one, are reported as data gaps but do not block loading

Complexity: O(R x C) per file for R rows and C columns, done once at import.
"""
from __future__ import annotations

import csv
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent / "data"


@dataclass(frozen=True)
class TableSchema:
    filename: str
    required: tuple[str, ...]
    optional: tuple[str, ...] = ()
    description: str = ""


SCHEMAS: dict[str, TableSchema] = {
    "salt_tokens": TableSchema(
        "salt_tokens.csv", ("token", "kind"),
        description="Salt / counter-ion / hydrate words stripped from generic names"),
    "route_markers": TableSchema(
        "route_markers.csv", ("marker", "kind", "route"),
        description="Parenthetical route/form markers, e.g. '(Ophthalmic)'"),
    "ingredient_aliases": TableSchema(
        "ingredient_aliases.csv", ("alias", "canonical"), ("note",),
        description="Naming variants mapped to the dataset's ingredient name"),
    "severity_levels": TableSchema(
        "severity_levels.csv", ("label", "rank"),
        description="Ordinal rank for severity labels"),
    "urgency_levels": TableSchema(
        "urgency_levels.csv",
        ("label", "rank", "emergency_entry_multiplier", "elective_multiplier"),
        description="Ordinal urgency rank and routing cost multipliers"),
    "interaction_edges": TableSchema(
        "interaction_edges.csv", ("drug_a", "drug_b", "severity", "explanation"),
        ("dataset", "source"),
        description="Drug-drug interaction edges"),
    "icd10_links": TableSchema(
        "icd10_links.csv", ("icd10_code", "target", "edge_type"),
        ("note", "dataset", "source"),
        description="ICD-10 code -> specialty / precaution edges"),
    "icd10_specialties": TableSchema(
        "icd10_specialties.csv", ("icd10_code", "specialty"),
        ("condition", "urgency", "source"),
        description="ICD-10 code -> specialty (and urgency, when supplied)"),
    "care_network": TableSchema(
        "care_network.csv", ("source", "target", "cost"),
        ("label", "cost_class", "dataset"),
        description="Weighted directed referral graph"),
}


@dataclass
class TableStatus:
    name: str
    filename: str
    loaded: bool = False
    rows: int = 0
    error: str | None = None
    missing_required_columns: list[str] = field(default_factory=list)
    missing_optional_columns: list[str] = field(default_factory=list)
    blank_optional_cells: dict[str, int] = field(default_factory=dict)
    skipped_rows: int = 0
    datasets: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "file": self.filename, "loaded": self.loaded, "rows": self.rows,
            "error": self.error,
            "missing_required_columns": self.missing_required_columns,
            "missing_optional_columns": self.missing_optional_columns,
            "blank_optional_cells": self.blank_optional_cells,
            "skipped_rows": self.skipped_rows,
            "datasets": self.datasets,
        }


def data_dir() -> Path:
    """Data folder; ``NIRVOR_ALGO_DATA_DIR`` overrides it (used by tests)."""
    override = os.environ.get("NIRVOR_ALGO_DATA_DIR", "").strip()
    return Path(override) if override else DATA_DIR


def _clean(value: Any) -> str:
    return " ".join(str(value).split()) if value is not None else ""


def load_table(name: str, directory: Path | None = None
               ) -> tuple[list[dict[str, str]], TableStatus]:
    """Load one schema-checked table. Never raises."""
    schema = SCHEMAS[name]
    status = TableStatus(name=name, filename=schema.filename)
    path = (directory or data_dir()) / schema.filename
    if not path.exists():
        status.error = "file not found"
        return [], status
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            header = [h.strip() for h in (reader.fieldnames or [])]
            reader.fieldnames = header
            status.missing_required_columns = [c for c in schema.required if c not in header]
            status.missing_optional_columns = [c for c in schema.optional if c not in header]
            if status.missing_required_columns:
                status.error = "missing required columns"
                return [], status
            rows: list[dict[str, str]] = []
            for raw in reader:
                row = {k: _clean(v) for k, v in raw.items() if k is not None}
                if any(not row.get(col) for col in schema.required):
                    status.skipped_rows += 1
                    continue
                for col in schema.optional:
                    if col in header and not row.get(col):
                        status.blank_optional_cells[col] = status.blank_optional_cells.get(col, 0) + 1
                dataset = row.get("dataset") or "unlabelled"
                status.datasets[dataset] = status.datasets.get(dataset, 0) + 1
                rows.append(row)
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        status.error = f"{type(exc).__name__}: {exc}"
        return [], status
    status.loaded = True
    status.rows = len(rows)
    if "dataset" not in schema.optional:
        status.datasets = {}
    return rows, status


def load_rank_table(name: str, directory: Path | None = None
                    ) -> tuple[dict[str, dict[str, float]], TableStatus]:
    """Load a label-keyed table whose non-label columns are numeric."""
    rows, status = load_table(name, directory)
    table: dict[str, dict[str, float]] = {}
    for row in rows:
        label = row["label"].lower()
        try:
            table[label] = {k: float(v) for k, v in row.items() if k != "label" and v}
        except ValueError:
            status.skipped_rows += 1
    status.rows = len(table)
    return table, status


def data_report(directory: Path | None = None) -> dict[str, Any]:
    """Status of every reference table, plus a flat list of data gaps."""
    tables: dict[str, Any] = {}
    gaps: list[str] = []
    for name, schema in SCHEMAS.items():
        _, status = load_table(name, directory)
        tables[name] = status.as_dict()
        if status.error:
            gaps.append(f"{schema.filename}: {status.error}"
                        + (f" ({', '.join(status.missing_required_columns)})"
                           if status.missing_required_columns else ""))
        for col in status.missing_optional_columns:
            gaps.append(f"{schema.filename}: optional column '{col}' is missing")
        for col, count in status.blank_optional_cells.items():
            gaps.append(f"{schema.filename}: column '{col}' is blank in {count} of "
                        f"{status.rows} rows")
        if status.skipped_rows:
            gaps.append(f"{schema.filename}: {status.skipped_rows} rows skipped "
                        "(blank required cell)")
        fixture_rows = status.datasets.get("fixture_demo", 0)
        if fixture_rows and fixture_rows == status.rows:
            gaps.append(f"{schema.filename}: all {fixture_rows} rows are fixture_demo "
                        "placeholder data (not clinically sourced)")
    return {"data_dir": str(directory or data_dir()), "tables": tables, "gaps": gaps}
