"""Bound configured request bodies before parsing, including chunked bodies."""
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class IssueBodyLimit:
    def __init__(self, app: ASGIApp, max_bytes: int = 256 * 1024, path: str = '/api/guest/issues',
                 method: str = 'POST', prefix: bool = False, suffix: str = '', contains: str = ''):
        self.app = app
        self.max_bytes = max_bytes
        self.path = path
        self.method = method
        self.prefix = prefix
        self.suffix = suffix
        self.contains = contains

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get('path', '')
        matches_path = path.startswith(self.path) if self.prefix else path == self.path
        matches_path = matches_path and (not self.suffix or path.endswith(self.suffix)) and (not self.contains or self.contains in path)
        if scope['type'] != 'http' or scope['method'] != self.method or not matches_path:
            await self.app(scope, receive, send)
            return
        chunks = bytearray()
        while True:
            message = await receive()
            if message['type'] == 'http.disconnect':
                return
            chunk = message.get('body', b'')
            if len(chunk) > self.max_bytes - len(chunks):
                await JSONResponse({'detail':'Request too large'}, status_code=413)(scope, receive, send)
                return
            chunks.extend(chunk)
            if not message.get('more_body', False):
                break
        body = bytes(chunks)
        delivered = False
        async def replay() -> Message:
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {'type':'http.request', 'body':body, 'more_body':False}
        await self.app(scope, replay, send)
