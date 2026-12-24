import assert from 'node:assert/strict';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');
const SERVER = path.join(ROOT, 'mcp', 'agy-ue-studio-mcp.mjs');

function sendSession(messages, useContentLength = false) {
  return new Promise((resolve, reject) => {
    const child = spawn(process.execPath, [SERVER], { cwd: ROOT, stdio: ['pipe', 'pipe', 'pipe'] });
    let stdout = Buffer.alloc(0);
    let stderr = '';
    child.stdout.on('data', (c) => { stdout = Buffer.concat([stdout, c]); });
    child.stderr.on('data', (c) => { stderr += c.toString('utf8'); });
    child.on('error', reject);
    child.on('close', (code) => {
      if (code !== 0) return reject(new Error(`MCP server exited ${code}: ${stderr}`));
      const responses = [];
      if (useContentLength) {
        let buf = stdout;
        while (buf.length > 0) {
          const sep = buf.indexOf('\r\n\r\n');
          if (sep === -1) break;
          const hdr = buf.toString('utf8', 0, sep);
          const m = hdr.match(/Content-Length:\s*(\d+)/i);
          if (!m) break;
          const len = parseInt(m[1], 10);
          const body = buf.toString('utf8', sep + 4, sep + 4 + len);
          responses.push(JSON.parse(body));
          buf = buf.subarray(sep + 4 + len);
        }
      } else {
        for (const line of stdout.toString('utf8').split('\n')) {
          if (line.trim()) responses.push(JSON.parse(line));
        }
      }
      resolve(responses);
    });

    for (const msg of messages) {
      const json = JSON.stringify(msg);
      if (useContentLength) {
        child.stdin.write(`Content-Length: ${Buffer.byteLength(json, 'utf8')}\r\n\r\n${json}`);
      } else {
        child.stdin.write(`${json}\n`);
      }
    }
    child.stdin.end();
  });
}

test('MCP stdio NDJSON handshake, tools, resources, and prompts', async () => {
  const responses = await sendSession([
    { jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2025-03-26', capabilities: {}, clientInfo: { name: 'test', version: '1.0' } } },
    { jsonrpc: '2.0', method: 'notifications/initialized' },
    { jsonrpc: '2.0', id: 2, method: 'ping' },
    { jsonrpc: '2.0', id: 3, method: 'tools/list' },
    { jsonrpc: '2.0', id: 4, method: 'tools/call', params: { name: 'studio_info', arguments: {} } },
    { jsonrpc: '2.0', id: 5, method: 'tools/call', params: { name: 'studio_doctor', arguments: {} } },
    { jsonrpc: '2.0', id: 6, method: 'tools/call', params: { name: 'studio_route_workflow', arguments: { command: '/setup-mcp' } } },
    { jsonrpc: '2.0', id: 7, method: 'tools/call', params: { name: 'studio_validate_path_guard', arguments: { writePath: 'Content/A.uasset' } } },
    { jsonrpc: '2.0', id: 8, method: 'tools/call', params: { name: 'studio_animloco_catalog', arguments: { module: 'layering' } } },
    { jsonrpc: '2.0', id: 9, method: 'resources/list' },
    { jsonrpc: '2.0', id: 10, method: 'resources/read', params: { uri: 'studio://manifest' } },
    { jsonrpc: '2.0', id: 11, method: 'prompts/list' },
    { jsonrpc: '2.0', id: 12, method: 'prompts/get', params: { name: 'ue-anim-architect', arguments: { target: 'SK_Mannequin' } } },
  ]);

  const byId = new Map(responses.map((r) => [r.id, r]));
  assert.equal(byId.get(1).result.serverInfo.name, 'agy-ue-studio');
  assert.deepEqual(byId.get(2).result, {});
  assert.equal(byId.get(3).result.tools.length, 19);

  const info = JSON.parse(byId.get(4).result.content[0].text);
  assert.equal(info.counts.agents, 52);
  assert.ok(info.counts.skills >= 172);

  const doc = JSON.parse(byId.get(5).result.content[0].text);
  assert.equal(doc.ok, true);

  const route = JSON.parse(byId.get(6).result.content[0].text);
  assert.equal(route.owner, 'tools-programmer');

  const guard = JSON.parse(byId.get(7).result.content[0].text);
  assert.equal(guard.writePath.decision, 'deny');

  const anim = JSON.parse(byId.get(8).result.content[0].text);
  assert.ok(anim.toolsetCount >= 1);

  assert.equal(byId.get(9).result.resources.length, 6);
  assert.equal(JSON.parse(byId.get(10).result.contents[0].text).name, 'agy-ue-studio');
  assert.equal(byId.get(11).result.prompts.length, 4);
  assert.match(byId.get(12).result.messages[0].content.text, /SK_Mannequin/);
});

test('MCP stdio Content-Length framing works identically', async () => {
  const responses = await sendSession([
    { jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2024-11-05' } },
    { jsonrpc: '2.0', id: 2, method: 'tools/call', params: { name: 'studio_inspect_ue_plugin_catalog', arguments: {} } },
  ], true);
  assert.equal(responses.length, 2);
  const plugins = JSON.parse(responses[1].result.content[0].text).plugins;
  assert.ok(plugins.every((p) => p.upluginExists === true));
});
