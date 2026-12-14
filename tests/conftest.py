"""统一隔离测试数据和凭据，防止 pytest 写入本地/生产配置。"""
import tempfile
import pytest
from app.core.config import settings
from app.repository.database import init_db


@pytest.fixture(scope="session", autouse=True)
def initialize_test_database():
    with tempfile.TemporaryDirectory(prefix="liteapp-tests-") as data_dir:
        patch = pytest.MonkeyPatch()
        patch.setattr(settings, "DATA_DIR", data_dir)
        patch.setattr(settings, "ADMIN_PASSWORD", "test-only-strong-password")
        patch.setattr(settings, "DEFAULT_OPENAI_API_KEY", "test-key-for-mocked-tests")
        patch.setenv("ADMIN_PASSWORD", "test-only-strong-password")
        # 旧测试可能通过配置接口保存 Key，禁止碰真实 .env。
        patch.setattr("app.api.system._update_env_file", lambda *_: None)
        try:
            init_db()
            yield
        finally:
            patch.undo()
