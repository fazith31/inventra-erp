"""Shared test base allowing dynamically provisioned `tenant_*` DB aliases in live MySQL tests."""
from django.db import connections
from django.db.backends.base.base import BaseDatabaseWrapper
from django.test import TransactionTestCase
from django.test.testcases import _DatabaseFailure


class LiveTenantTransactionTestCase(TransactionTestCase):
    """TransactionTestCase that permits dynamically registered `tenant_*` DB aliases."""

    databases = "__all__"

    @classmethod
    def ensure_connection_patch_method(cls):
        real_ensure_connection = BaseDatabaseWrapper.ensure_connection

        def patched_ensure_connection(self, *args, **kwargs):
            if (
                self.connection is None
                and self.alias not in cls.databases
                and not self.alias.startswith("tenant_")
                and self.alias in connections
            ):
                message = cls._disallowed_database_msg % {
                    "test": f"{cls.__module__}.{cls.__qualname__}",
                    "alias": self.alias,
                    "operation": "threaded connections",
                }
                return _DatabaseFailure(self.ensure_connection, message)()
            real_ensure_connection(self, *args, **kwargs)

        return patched_ensure_connection
