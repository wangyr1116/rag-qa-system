import os
from pathlib import Path

def resolve_source_paths() -> list[str]:
    if os.getenv("RAG_CORPUS", "").strip() == "refund":
        return ["data/sample.txt", "data/rag_operations.txt", "data/local_refund_runbook.md", "data/external_refund_sources.md"]
    directory = os.getenv("RAG_DOCUMENT_DIR", "").strip()
    if not directory:
        return ["data/sample.txt", "data/rag_operations.txt"]
    return list_document_paths(Path(directory))


def list_document_paths(root: Path) -> list[str]:
    if not root.is_dir():
        raise ValueError(f"资料目录不存在或不是文件夹：{root}")
    paths = sorted(
        path for path in root.iterdir()
        if path.is_file() and path.suffix.lower() in {".txt", ".md"}
    )
    if not paths:
        raise ValueError(f"资料目录中没有 txt 或 md 文件：{root}")
    empty_paths = [path for path in paths if not path.read_text(encoding="utf-8").strip()]
    if empty_paths:
        raise ValueError(f"资料文件内容为空：{empty_paths}")
    return [str(path) for path in paths]


def resolve_version_paths() -> tuple[dict[str, list[str]], str | None]:
    if os.getenv("RAG_CORPUS", "").strip() == "refund":
        return {}, None
    directory = os.getenv("RAG_VERSION_DOCUMENT_DIR", "").strip()
    default_version = os.getenv("RAG_DEFAULT_VERSION", "").strip()
    if not directory:
        if os.getenv("RAG_DOCUMENT_DIR", "").strip():
            return {}, None
        root = Path(__file__).resolve().parents[1] / "knowledge" / "pydantic_official"
        default_version = default_version or "2.7"
    else:
        root = Path(directory)
    if not root.is_dir():
        raise ValueError(f"版本资料目录不存在或不是文件夹：{root}")
    version_directories = {path.name: path for path in sorted(root.iterdir()) if path.is_dir()}
    if default_version not in version_directories:
        raise ValueError("RAG_DEFAULT_VERSION 必须指定一个存在的版本资料子目录")
    return {
        version: list_document_paths(path) for version, path in version_directories.items()
    }, default_version


SOURCE_PATHS = resolve_source_paths()
CHUNKING = os.getenv("RAG_CHUNKING", "fixed" if os.getenv("RAG_CORPUS", "").strip() == "refund" else "paragraph").strip()
if CHUNKING not in {"fixed", "paragraph", "markdown_sections", "markdown_tokens"}:
    raise ValueError(f"未知切块策略：{CHUNKING}")
CHUNK_SIZE, CHUNK_OVERLAP = 150, 30
