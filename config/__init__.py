"""InventoryPro ERP Django project package.

Prefer `mysqlclient` (C driver) when installed; fall back cleanly to pure-Python
`PyMySQL` so the project runs seamlessly on Windows and Python 3.14+ as well.
"""

try:
    import MySQLdb  # noqa: F401
except ImportError:
    import pymysql

    # Django checks MySQLdb.__version__ / version_info compatibility
    pymysql.version_info = (2, 2, 7, "final", 0)
    pymysql.install_as_MySQLdb()

from .celery import app as celery_app  # noqa: E402

__all__ = ("celery_app",)
