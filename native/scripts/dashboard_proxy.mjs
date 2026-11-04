// Preserve the existing Cloudflare Access /dashboard route without a second bot.
import http from 'node:http';

const prefix = '/dashboard';
function upstream(req) {
  const url = new URL(req.url, 'http://localhost');
  if (url.pathname !== prefix && !url.pathname.startsWith(prefix + '/')) return null;
  return { hostname: '127.0.0.1', port: 4610, method: req.method,
    path: (url.pathname.slice(prefix.length) || '/') + url.search,
    headers: { ...req.headers, 'x-forwarded-prefix': prefix,
      'x-forwarded-proto': 'https', 'x-forwarded-host': 'john.raftfeed.dev' } };
}
const server = http.createServer((req, res) => {
  if (req.url === '/') { res.writeHead(302, { Location: prefix + '/' }); res.end(); return; }
  const options = upstream(req);
  if (!options) { res.writeHead(404); res.end(); return; }
  const proxy = http.request(options, reply => {
    res.writeHead(reply.statusCode, reply.headers); reply.pipe(res);
  });
  proxy.on('error', () => { if (!res.headersSent) res.writeHead(502); res.end(); });
  req.on('aborted', () => proxy.destroy());
  req.pipe(proxy);
});
server.on('upgrade', (req, socket, head) => {
  const options = upstream(req);
  if (!options) { socket.end('HTTP/1.1 404 Not Found\r\n\r\n'); return; }
  const proxy = http.request(options);
  proxy.on('upgrade', (reply, remote, remoteHead) => {
    socket.write(`HTTP/1.1 ${reply.statusCode} ${reply.statusMessage}\r\n`);
    for (const [key, value] of Object.entries(reply.headers)) {
      for (const item of Array.isArray(value) ? value : [value]) socket.write(`${key}: ${item}\r\n`);
    }
    socket.write('\r\n');
    if (remoteHead.length) socket.write(remoteHead);
    if (head.length) remote.write(head);
    socket.on('error', () => remote.destroy()); remote.on('error', () => socket.destroy());
    socket.pipe(remote).pipe(socket);
  });
  proxy.on('response', reply => {
    socket.end(`HTTP/1.1 ${reply.statusCode} ${reply.statusMessage}\r\nConnection: close\r\n\r\n`);
    reply.resume();
  });
  proxy.on('error', () => socket.destroy()); proxy.end();
});
server.listen(4600, '127.0.0.1');
