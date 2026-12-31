from __future__ import annotations

from dataclasses import dataclass, field

from src.diagnostics.cbc_engine import (
    CBCAnalysisResult,
    CBCAnalyzer,
)
from src.diagnostics.cbc_normalizer import (
    normalize_cbc_result,
)

from src.diagnostics.glycemic_engine import (
    GlycemicAnalysisResult,
    GlycemicAnalyzer,
)
from src.diagnostics.glycemic_normalizer import (
    normalize_glycemic_result,
)

from src.diagnostics.liver_engine import (
    LiverAnalysisResult,
    LiverAnalyzer,
)
from src.diagnostics.liver_normalizer import (
    normalize_liver_result,
)

from src.diagnostics.lipid_engine import (
    LipidAnalysisResult,
    LipidAnalyzer,
)
from src.diagnostics.lipid_normalizer import (
    normalize_lipid_result,
)

from src.diagnostics.renal_engine import (
    RenalAnalysisResult,
    RenalAnalyzer,
)
from src.diagnostics.renal_normalizer import (
    normalize_renal_result,
)

from src.diagnostics.lab_image_extractor import (
    ExtractedLabReport,
)
from src.diagnostics.lab_numbers import (
    is_finite_number,
)
from src.diagnostics.lab_types import (
    LabValue,
)

@dataclass(frozen=True)
class PathologyValueTrace:
    raw_name: str
    panel: str | None
    canonical_name: str | None
    value: float | None
    unit: str | None
    reference_min: float | None
    reference_max: float | None
    reference_text: str | None

    # low / normal / high / unknown
    flag: str

    # mapped / unreadable / unmapped
    mapping_status: str

    # Position of the extracted result in report.results (Folder 19 P0).
    # The persistence contract matches traces to results by this index,
    # never by name, so repeated test names keep their order.
    result_index: int | None = None

@dataclass
class PathologyProcessorResult:
    cbc: CBCAnalysisResult | None = None
    glycemic: GlycemicAnalysisResult | None = None
    renal: RenalAnalysisResult | None = None
    liver: LiverAnalysisResult | None = None
    lipid: LipidAnalysisResult | None = None

    detected_panels: list[str] = field(
        default_factory=list
    )

    skipped_unreadable: list[str] = field(
        default_factory=list
    )

    unmapped_tests: list[str] = field(
        default_factory=list
    )

    value_traces: list[
        PathologyValueTrace
    ] = field(
        default_factory=list
    )


class PathologyProcessorError(RuntimeError):
    """An internal invariant of the processor was broken."""


PANEL_NORMALIZERS = (
    ("cbc", normalize_cbc_result),
    ("glycemic", normalize_glycemic_result),
    ("renal", normalize_renal_result),
    ("liver", normalize_liver_result),
    ("lipid", normalize_lipid_result),
)


class PathologyProcessor:
    """
    Deterministic pathology orchestration layer.

    Responsibilities:
    - accept one structured lab report
    - detect which analyzers are relevant
    - send each recognized test to the correct analyzer
    - preserve unreadable/unmapped tests
    - keep one trace per extracted result, in report order

    This is NOT the conversational Pathology Agent.
    """

    def __init__(self):
        self.cbc_analyzer = CBCAnalyzer()
        self.glycemic_analyzer = GlycemicAnalyzer()
        self.renal_analyzer = RenalAnalyzer()
        self.liver_analyzer = LiverAnalyzer()
        self.lipid_analyzer = LipidAnalyzer()

    def process(
        self,
        report: ExtractedLabReport,
    ) -> PathologyProcessorResult:
        result = PathologyProcessorResult()
        traces: list[PathologyValueTrace] = []

        # ----------------------------------------------------
        # Assign every extracted result to at most one panel,
        # remembering its position in the report.
        # ----------------------------------------------------
        by_panel: dict[str, list] = {
            panel_name: []
            for panel_name, _ in PANEL_NORMALIZERS
        }
        assigned: set[int] = set()

        for index, extracted in enumerate(report.results):
            matches = [
                (panel_name, normalized)
                for panel_name, normalize in PANEL_NORMALIZERS
                if (normalized := normalize(extracted)) is not None
            ]
            if len(matches) > 1:
                raise PathologyProcessorError(
                    f"Result {index} matched more than one panel: "
                    f"{[panel for panel, _ in matches]}"
                )
            if matches:
                panel_name, normalized = matches[0]
                by_panel[panel_name].append(
                    (index, normalized)
                )
                assigned.add(index)

        groups = [
            ("cbc", self.cbc_analyzer),
            ("glycemic", self.glycemic_analyzer),
            ("renal", self.renal_analyzer),
            ("liver", self.liver_analyzer),
            ("lipid", self.lipid_analyzer),
        ]

        for panel_name, analyzer in groups:
            entries = by_panel[panel_name]

            if not entries:
                continue

            readable: list = []

            for index, item in entries:
                # A value that is missing or not a finite number is
                # unreadable: it is never compared with a range.
                if not is_finite_number(item.value):
                    traces.append(
                        PathologyValueTrace(
                            raw_name=item.raw_name,
                            panel=panel_name,
                            canonical_name=item.name,
                            value=None,
                            unit=item.unit,
                            reference_min=item.reference_min,
                            reference_max=item.reference_max,
                            reference_text=item.reference_text,
                            flag="unknown",
                            mapping_status="unreadable",
                            result_index=index,
                        )
                    )
                    result.skipped_unreadable.append(
                        item.raw_name
                    )
                    continue

                readable.append(
                    (index, item)
                )

            if not readable:
                continue

            analysis = analyzer.analyze(
                [
                    LabValue(
                        name=item.name,
                        value=float(item.value),
                        unit=item.unit or "",
                        reference_min=item.reference_min,
                        reference_max=item.reference_max,
                        reference_min_exclusive=getattr(item, "reference_min_exclusive", False),
                        reference_max_exclusive=getattr(item, "reference_max_exclusive", False),
                    )
                    for _, item in readable
                ]
            )

            if len(analysis.findings) != len(readable):
                raise RuntimeError(
                    f"{panel_name} analyzer returned "
                    "an unexpected number of findings."
                )

            for (index, item), finding in zip(
                readable,
                analysis.findings,
                strict=True,
            ):
                if finding.name != item.name:
                    raise RuntimeError(
                        f"{panel_name} analyzer finding "
                        "order does not match normalized values."
                    )

                traces.append(
                    PathologyValueTrace(
                        raw_name=item.raw_name,
                        panel=panel_name,
                        canonical_name=item.name,
                        value=float(item.value),
                        unit=item.unit,
                        reference_min=item.reference_min,
                        reference_max=item.reference_max,
                        reference_text=item.reference_text,
                        flag=finding.flag.value,
                        mapping_status="mapped",
                        result_index=index,
                    )
                )

            setattr(
                result,
                panel_name,
                analysis,
            )
            result.detected_panels.append(
                panel_name
            )

        for index, extracted in enumerate(report.results):
            if index in assigned:
                continue
            result.unmapped_tests.append(
                extracted.raw_name
            )
            traces.append(
                PathologyValueTrace(
                    raw_name=extracted.raw_name,
                    panel=None,
                    canonical_name=None,
                    value=(
                        float(extracted.value)
                        if is_finite_number(extracted.value)
                        else None
                    ),
                    unit=extracted.unit,
                    reference_min=extracted.reference_min,
                    reference_max=extracted.reference_max,
                    reference_text=extracted.reference_text,
                    flag="unknown",
                    mapping_status="unmapped",
                    result_index=index,
                )
            )

        result.value_traces = sorted(
            traces,
            key=lambda trace: trace.result_index,
        )

        result.skipped_unreadable = list(
            dict.fromkeys(
                result.skipped_unreadable
            )
        )

        return result
