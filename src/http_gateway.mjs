import { createHash, timingSafeEqual } from 'node:crypto';
import { createServer } from 'node:http';
import { isIP } from 'node:net';
import { Readable } from 'node:stream';
import { pipeline } from 'node:stream/promises';
import { pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';
import { createMcpHandler } from '@modelcontextprotocol/server';
import { resolveRuntimePaths } from './client.mjs';
import { TraceRecorder } from './core/telemetry.mjs';
import { createArcgisMcpServer } from './mcp.mjs';

const tokenPattern = /^[A-Za-z0-9._~+/-]+=*$/;
const digest = value => createHash('sha256').update(value).digest();
const headerNames = 'Authorization, Content-Type, MCP-Protocol-Version, MCP-Session-Id, Mcp-Method, Mcp-Name, Last-Event-ID, traceparent';

function validateOrigins(origins) {
  return new Set(origins.map(origin => {
    const url = new URL(origin);
    if (url.origin !== origin || !['http:', 'https:'].includes(url.protocol)) throw new Error('Allowed Origins must be exact HTTP(S) origins');
    return origin;
  }));
}

function reject(res, status, message, headers = {}) {
  res.writeHead(status, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store', Connection: 'close', ...headers });
  res.end(JSON.stringify({ jsonrpc: '2.0', id: null, error: { code: -32000, message } }));
}

export async function startHttpGateway({ host = '127.0.0.1', port = 8787, allowNonLoopback = false, allowedHosts = [],
  token, allowedOrigins = [], maxBodyBytes = 1024 * 1024, paths = resolveRuntimePaths() } = {}) {
  const loopback = host === '127.0.0.1' || host === '::1';
  if (!loopback && !allowNonLoopback) throw new Error('Non-loopback binding requires --allow-non-loopback');
  if (!isIP(host)) throw new Error('Bind host must be an IP address');
  if (!loopback && !allowedHosts.length) throw new Error('Non-loopback binding requires an explicit Host allowlist');
  if (!Number.isInteger(port) || port < 0 || port > 65535) throw new Error('Invalid HTTP port');
  if (!Number.isSafeInteger(maxBodyBytes) || maxBodyBytes < 1 || maxBodyBytes > 2 * 1024 * 1024) throw new Error('Invalid request body limit');
  if (typeof token !== 'string' || token.length > 4096 || !tokenPattern.test(token)) throw new Error('A valid provisioned Bearer credential is required');
  const tokenHash = digest(token);
  const origins = validateOrigins(allowedOrigins);
  const hosts = new Set(allowedHosts.map(value => value.toLowerCase()));
  const telemetry = new TraceRecorder(paths.stateDir);
  const handler = createMcpHandler(() => createArcgisMcpServer({ paths, telemetry, startCompanion: false, exposeTelemetry: true }),
    { legacy: 'stateless', maxRequestBodySize: maxBodyBytes });

  let baseUrl;
  const server = createServer({ requestTimeout: 15000, headersTimeout: 10000, maxHeaderSize: 8192 }, (req, res) => {
    if (req.headersDistinct.host?.length !== 1 || !hosts.has(req.headers.host.toLowerCase())) return reject(res, 403, 'Host not allowed');
    const origin = req.headers.origin;
    if (origin !== undefined && (req.headersDistinct.origin.length !== 1 || !origins.has(origin))) return reject(res, 403, 'Origin not allowed');
    if (req.url !== '/mcp') return reject(res, 404, 'Unknown route');
    res.setHeader('Cache-Control', 'no-store');
    if (origin !== undefined) {
      res.setHeader('Vary', 'Origin');
      res.setHeader('Access-Control-Allow-Origin', origin);
      res.setHeader('Access-Control-Expose-Headers', 'MCP-Session-Id, MCP-Protocol-Version');
    }
    if (req.method === 'OPTIONS' && origin !== undefined) {
      res.writeHead(204, { 'Access-Control-Allow-Methods': 'GET, POST, DELETE, OPTIONS', 'Access-Control-Allow-Headers': headerNames });
      res.end();
      return;
    }
    const bearer = req.headersDistinct.authorization?.length === 1 && /^Bearer ([A-Za-z0-9._~+/-]+=*)$/i.exec(req.headers.authorization)?.[1];
    const matched = timingSafeEqual(tokenHash, digest(bearer || ''));
    if (!matched || !bearer) return reject(res, 401, 'Bearer authentication required', { 'WWW-Authenticate': 'Bearer realm="arcgis-pro-agent"' });
    if (!['POST', 'GET', 'DELETE'].includes(req.method)) return reject(res, 405, 'Method not allowed', { Allow: 'POST, GET, DELETE, OPTIONS' });
    if (Number(req.headers['content-length']) > maxBodyBytes) return reject(res, 413, 'Request body is too large');
    if (req.method !== 'POST' && (req.headers['transfer-encoding'] || Number(req.headers['content-length']) > 0)) return reject(res, 400, 'This method does not accept a body');

    const cancel = new AbortController();
    res.once('close', () => cancel.abort());
    const headers = new Headers();
    for (const name of ['accept', 'content-type', 'mcp-protocol-version', 'mcp-session-id', 'mcp-method', 'mcp-name', 'last-event-id']) {
      if (req.headers[name] !== undefined) headers.set(name, String(req.headers[name]));
    }
    const request = new Request(baseUrl, { method: req.method, headers, signal: cancel.signal,
      ...(req.method === 'POST' && { body: Readable.toWeb(req), duplex: 'half' }) });
    const parent = req.headersDistinct.traceparent?.length === 1 ? req.headers.traceparent : null;
    void telemetry.run('http.mcp', { parent, kind: 2 }, async () => {
      const response = await handler.fetch(request);
      res.writeHead(response.status, Object.fromEntries(response.headers));
      if (response.body) await pipeline(Readable.fromWeb(response.body), res);
      else res.end();
      return { status: response.status >= 400 ? 'error' : 'ok' };
    }).catch(() => {
      if (!res.headersSent && !res.destroyed) reject(res, 500, 'MCP request failed');
      else res.destroy();
    });
  });

  try {
    await new Promise((resolve, rejectListen) => {
      server.once('error', rejectListen);
      server.listen({ host, port, exclusive: true }, () => {
        server.removeListener('error', rejectListen);
        const authority = `${host.includes(':') ? `[${host}]` : host}:${server.address().port}`;
        if (loopback) {
          hosts.add(authority);
          hosts.add(`localhost:${server.address().port}`);
        }
        baseUrl = `http://${authority}/mcp`;
        resolve();
      });
    });
  } catch (error) {
    await handler.close();
    telemetry.close();
    throw error;
  }

  let closing;
  return { url: baseUrl, address: server.address(), close() {
    return closing ??= (async () => {
      const closed = new Promise((resolve, rejectClose) => server.close(error => error ? rejectClose(error) : resolve()));
      const deadline = setTimeout(() => server.closeAllConnections(), 5000).unref();
      try { await handler.close(); await closed; }
      finally { clearTimeout(deadline); telemetry.close(); }
    })();
  } };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const { values } = parseArgs({ options: { host: { type: 'string' }, port: { type: 'string' },
    'allow-non-loopback': { type: 'boolean' }, 'allow-origin': { type: 'string', multiple: true },
    'allow-host': { type: 'string', multiple: true } } });
  const token = process.env.ARCGIS_PRO_AGENT_HTTP_TOKEN;
  delete process.env.ARCGIS_PRO_AGENT_HTTP_TOKEN;
  const gateway = await startHttpGateway({ token, host: values.host, port: values.port === undefined ? undefined : Number(values.port),
    allowNonLoopback: values['allow-non-loopback'], allowedOrigins: values['allow-origin'], allowedHosts: values['allow-host'] });
  console.log(gateway.url);
  for (const signal of ['SIGINT', 'SIGTERM']) process.once(signal, () => {
    gateway.close().catch(() => { process.exitCode = 1; });
  });
}
