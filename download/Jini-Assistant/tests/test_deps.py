
def test_classroom_dependencies_importable():
    import googleapiclient.discovery
    assert googleapiclient.discovery is not None
