"""DIRECT_WRITE_BAN (gate-fix round 4): a direct write outside the declared writers is reported whatever it is imported
as, and the forms a paired check found missing are caught. Reads, temp files and str.replace stay quiet."""
import ast
import contextlib
import io
import textwrap
import unittest
from pathlib import Path

from tests.fitness.core import FitnessState
from tests.fitness.rules_python import BackendFitnessVisitor

WRITES = {
    "from os import replace\nreplace(a, b)": "os.replace",
    "from os import replace as swap\nswap(a, b)": "os.replace",
    "import os as o\no.rename(a, b)": "os.rename",
    "import shutil as sh\nsh.copyfile(a, b)": "shutil.copyfile",
    "from shutil import rmtree\nrmtree(a)": "shutil.rmtree",
    "from shutil import move\nmove(a, b)": "shutil.move",
    "import os\nos.open(p, os.O_WRONLY)": "os.open",
    "import os\nos.symlink(a, b)": "os.symlink",
    "import os\nos.truncate(p, 0)": "os.truncate",
    "import io\nio.open(p, 'w')": "io.open",
    "import codecs\ncodecs.open(p, 'a')": "codecs.open",
    "open(p, mode_from_caller)": "open",
    "path.open('w')": "open",
    "path.open(mode='a')": "open",
    "path.touch()": "touch",
    "path.symlink_to(target)": "symlink_to",
    "path.hardlink_to(target)": "hardlink_to",
    "path.replace(target)": "replace",
    "tar.extractall(dest)": "extractall",
    "import tarfile\ntarfile.open(p, 'w:gz')": "tarfile.open",
    "import gzip\ngzip.open(p, 'wb')": "gzip.open",
    "from zipfile import ZipFile\nZipFile(p, 'w')": "zipfile.ZipFile",
    "import zipfile\nzipfile.ZipFile(p, mode='a')": "zipfile.ZipFile",
    "import io\nio.FileIO(p, 'w')": "io.FileIO",
    "import shutil\nshutil.make_archive(base, 'zip', root)": "shutil.make_archive",
    "from pathlib import Path\nPath.open(p, 'w')": "open",
    "import os\nos.open(p, os.O_WRONLY | os.O_CREAT)": "os.open",
    "import os\nos.open(p, 1)": "os.open",
    "import os\nos.open(p, os.O_RDONLY | 0o1100)": "os.open",
    "from pathlib import Path\nPath.touch(p)": "touch",
    "from pathlib import Path\nPath.rename(a, b)": "rename",
    "from pathlib import Path\nPath.symlink_to(p, t)": "symlink_to",
    "from pathlib import Path\nPath.replace(a, b)": "replace",
    "import gzip\ngzip.GzipFile(p, 'wb')": "gzip.GzipFile",
    "import tarfile\ntarfile.TarFile(p, 'w')": "tarfile.TarFile",
}
QUIET = [
    "open(p)",
    "open(p, 'r')",
    "path.open()",
    "path.open('rb')",
    "opener.open(request, timeout=5)",
    "text.replace('a', 'b')",
    "import os\nos.path.exists(p)",
    "import io\nio.open(p)",
    "import tempfile\ntempfile.NamedTemporaryFile('w')",
    "zf.open('data.json')",
    "webbrowser.open('http://localhost:8000')",
    "opener.open('https://example.com')",
    "import os\nos.open(p, os.O_RDONLY)",
    "import os\nos.open(p, os.O_RDONLY | os.O_CLOEXEC)",
    "import tarfile\ntarfile.open(p)",
    "import zipfile\nzipfile.ZipFile(p)",
    "from pathlib import Path\nPath.open(p)",
    "import io, zipfile\nbuf = io.BytesIO()\nzipfile.ZipFile(buf, 'w')",
    "import tempfile, zipfile\nspool = tempfile.SpooledTemporaryFile()\nzipfile.ZipFile(spool, mode='w')",
    "import io, zipfile\nzipfile.ZipFile(io.BytesIO(), 'w')",
    "import tarfile\ntarfile.open(p, 'r:xz')",
    "import tarfile\ntarfile.open(fileobj=buf, mode='w:gz')",
    "import os\nos.open(p, flags=os.O_RDONLY)",
]


def _scan(snippet: str, rel: str = "insetu/core/demo_writer.py") -> str:
    fake_path = Path(__file__).resolve().parent.parent.parent / rel
    prev = FitnessState.violations_found
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            BackendFitnessVisitor(fake_path, fake_path.name, is_test=False).visit(ast.parse(textwrap.dedent(snippet)))
    finally:
        FitnessState.violations_found = prev
    return buf.getvalue()


class TestTheDirectWriteRule(unittest.TestCase):
    def test_each_write_is_reported_by_what_it_is(self):
        for snippet, canon in WRITES.items():
            with self.subTest(snippet=snippet):
                out = _scan(snippet)
                self.assertIn("DIRECT_WRITE_BAN", out)
                self.assertIn(f"Direct write '{canon}'", out)

    def test_reads_temp_files_and_string_replace_stay_quiet(self):
        for snippet in QUIET:
            with self.subTest(snippet=snippet):
                self.assertNotIn("DIRECT_WRITE_BAN", _scan(snippet))

    def test_a_declared_writer_may_write(self):
        self.assertNotIn("DIRECT_WRITE_BAN", _scan("import os\nos.open(p, os.O_WRONLY)", rel="insetu/core/attestations.py"))


if __name__ == "__main__":
    unittest.main()
