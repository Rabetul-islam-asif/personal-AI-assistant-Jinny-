import pytest

def test_classroom_dependencies_importable():
    import googleapiclient.discovery
    import google_auth_oauthlib.flow
    import google.auth.transport.requests
    assert googleapiclient.discovery is not None
