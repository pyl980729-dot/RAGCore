"""RAGCore native DOCX parser package.

The :mod:`parse_document` / :mod:`numbering_resolver` / :mod:`table_extractor` /
:mod:`drawing_image_extractor` / :mod:`utils` / :mod:`omml` modules ship the
upstream DOCX extraction logic verbatim (with imports localized for the new
package path).

The pipeline-side orchestration (extract → IR → sidecar) runs through the
parser registry in :class:`ragcore.pipeline._PipelineMixin` so the native and
MinerU engines share one shape; see :mod:`ragcore.parser.docx.ir_builder`
for the engine IR builder.
"""

__all__: list[str] = []
