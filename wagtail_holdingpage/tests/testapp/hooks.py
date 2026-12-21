calls = []


def recording_hook(request):
    """Record each request path the middleware runs hooks for; never allow."""
    calls.append(request.path)
    return False
