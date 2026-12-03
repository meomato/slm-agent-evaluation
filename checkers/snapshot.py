"""Read a small fixture into a file-content snapshot without changing it."""

from pathlib import Path


def snapshot(folder: Path) -> dict[str, bytes]:
    if not folder.is_dir():
        raise NotADirectoryError(folder)

    # Each key is a relative path; its value is the file's actual bytes.
    files = {}
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            # Normalize keys without storing the machine-specific root path.
            relative_path = path.relative_to(folder).as_posix()
            files[relative_path] = path.read_bytes()
    return files


if __name__ == "__main__":
    project_root = Path(__file__).resolve().parent.parent
    initial = project_root / "scenarios" / "dev" / "write_text_01" / "initial"
    before = snapshot(initial)
    print(before)
