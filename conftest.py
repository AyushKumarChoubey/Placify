import os

# Ensure KEK_V1 is set for encryption tests during pytest execution
os.environ.setdefault("KEK_V1", "MDEyMzQ1Njc4OTAxMjM0NTY3ODkwMTIzNDU2Nzg5MDE=")
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-placify-development-and-testing-only")
os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret-key-for-placify-development-and-testing-only")
