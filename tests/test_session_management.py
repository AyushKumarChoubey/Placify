import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def setUpModule():
    """Import app modules from an isolated cwd."""
    global auth_router, session_manager
    temp_cwd = tempfile.TemporaryDirectory(prefix="placify-session-tests-")
    previous_cwd = os.getcwd()
    try:
        os.chdir(temp_cwd.name)
        from backend.routers import auth as auth_routes
        from backend.services.session_management import session_manager as sm
        auth_router = auth_routes
        session_manager = sm
    finally:
        os.chdir(previous_cwd)
        temp_cwd.cleanup()


class SessionManagementTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await session_manager.initialize()

    async def asyncTearDown(self):
        await session_manager.close()

    async def test_session_creation_and_rotation(self):
        user_id = 1
        role = "seeker"

        # Create
        token1, family1 = await session_manager.create_session(user_id, role)
        self.assertIsNotNone(token1)

        # Rotate
        new_token, new_family, payload, error = await session_manager.rotate_refresh_token(token1)
        self.assertIsNone(error)
        self.assertEqual(new_family, family1)
        self.assertNotEqual(new_token, token1)
        self.assertEqual(payload["user_id"], user_id)

        # Old token should be invalid - reuse detection should trigger family revocation
        _, _, _, error2 = await session_manager.rotate_refresh_token(token1)
        self.assertEqual(error2, "Session has been revoked.")

    async def test_reuse_detection_revokes_family(self):
        user_id = 2
        role = "seeker"

        token1, family1 = await session_manager.create_session(user_id, role)

        # Rotate to get token2
        token2, _, _, _ = await session_manager.rotate_refresh_token(token1)

        # Rotate to get token3
        token3, _, _, _ = await session_manager.rotate_refresh_token(token2)

        # Attempt to reuse token1 (should trigger revocation)
        _, _, _, error1 = await session_manager.rotate_refresh_token(token1)
        self.assertEqual(error1, "Session has been revoked.")

        # Attempt to use token3 (should now be revoked)
        _, _, _, error3 = await session_manager.rotate_refresh_token(token3)
        self.assertEqual(error3, "Session has been revoked.")

    async def test_logout_revokes_session(self):
        user_id = 3
        token, _ = await session_manager.create_session(user_id, "seeker")

        revoked = await session_manager.revoke_session(token)
        self.assertTrue(revoked)

        _, _, _, error = await session_manager.rotate_refresh_token(token)
        self.assertEqual(error, "Session has been revoked.")

if __name__ == "__main__":
    unittest.main()
