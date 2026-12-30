from .rules_python import check_python_files
from .rules_javascript import check_javascript_files
from .rules_css import check_css_files
from .rules_python_floor import check_python_version_floor
from .rules_core_folders import check_core_module_folders

def run_all():
    check_python_files()
    check_python_version_floor()
    check_core_module_folders(report=True)
    check_javascript_files()
    check_css_files()