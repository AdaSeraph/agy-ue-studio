import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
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

test('MCP stdio NDJSON handshake, 20 tools, resources, prompts, and AnimLoco filters', async () => {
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
    { jsonrpc: '2.0', id: 13, method: 'tools/call', params: { name: 'studio_list_hooks', arguments: {} } },
    { jsonrpc: '2.0', id: 14, method: 'tools/call', params: { name: 'studio_animloco_catalog', arguments: { tool: 'describe_montage' } } },
  ]);

  const byId = new Map(responses.map((r) => [r.id, r]));
  assert.equal(byId.get(1).result.serverInfo.name, 'agy-ue-studio');
  assert.deepEqual(byId.get(2).result, {});
  assert.equal(byId.get(3).result.tools.length, 20);
  assert.ok(byId.get(3).result.tools.some((t) => t.name === 'studio_animloco_cli'));

  const info = JSON.parse(byId.get(4).result.content[0].text);
  assert.equal(info.counts.agents, 52);
  assert.ok(info.counts.skills >= 172);
  assert.equal(info.counts.legacyHooks, undefined);
  assert.equal(info.counts.builtinMcpTools, 20);
  assert.ok(typeof info.counts.animlocoDecoratorCount === 'number');
  assert.ok(typeof info.counts.animlocoUniquePerModule === 'number');
  assert.ok(typeof info.counts.animlocoUniqueGlobal === 'number');

  const doc = JSON.parse(byId.get(5).result.content[0].text);
  assert.equal(doc.ok, true);
  assert.ok(doc.checks.some((c) => c.name === 'catalogs' && c.ok));
  assert.ok(doc.checks.some((c) => c.name === 'legacy-removed' && c.ok));
  assert.ok(doc.checks.some((c) => c.name === 'config-schema' && c.ok));

  const route = JSON.parse(byId.get(6).result.content[0].text);
  assert.equal(route.owner, 'tools-programmer');

  const guard = JSON.parse(byId.get(7).result.content[0].text);
  assert.equal(guard.writePath.decision, 'deny');

  const anim = JSON.parse(byId.get(8).result.content[0].text);
  assert.ok(anim.toolsetCount >= 1);
  assert.ok(typeof anim.toolsetClassCount === 'number');
  assert.ok(typeof anim.decoratorCount === 'number');

  assert.equal(byId.get(9).result.resources.length, 6);
  assert.equal(JSON.parse(byId.get(10).result.contents[0].text).name, 'agy-ue-studio');
  assert.equal(byId.get(11).result.prompts.length, 4);
  assert.match(byId.get(12).result.messages[0].content.text, /SK_Mannequin/);

  const hooks = JSON.parse(byId.get(13).result.content[0].text);
  assert.equal(hooks.legacyBashHooks, undefined);
  assert.equal(hooks.configResolver, 'hooks/lib/project-config.mjs');
  assert.equal(hooks.configSchema, 'studio/config-schema.json');

  const toolFilter = JSON.parse(byId.get(14).result.content[0].text);
  assert.equal(toolFilter.toolsetCount, 1);
  assert.equal(toolFilter.toolsets[0].tools[0].name, 'describe_montage');
});

test('MCP studio_animloco_cli enforces Option B port range (8011..8029, default 8017, never 8000) and blocks extraArgs port bypasses', async (t) => {
  const tmpProj = fs.mkdtempSync(path.join(os.tmpdir(), 'agy-ue-mcp-'));
  t.after(() => fs.rmSync(tmpProj, { recursive: true, force: true }));
  fs.writeFileSync(path.join(tmpProj, 'project.yaml'), 'engine:\n  name: Unreal\nmodes:\n  rigor: standard\n', 'utf8');
  const dummyUproj = path.join(tmpProj, 'Dummy.uproject');
  fs.writeFileSync(dummyUproj, '{}', 'utf8');

  const responses = await sendSession([
    { jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name: 'studio_animloco_cli', arguments: { subcommand: 'status', port: 8000 } } },
    { jsonrpc: '2.0', id: 2, method: 'tools/call', params: { name: 'studio_animloco_cli', arguments: { subcommand: 'status', port: 8010 } } },
    { jsonrpc: '2.0', id: 3, method: 'tools/call', params: { name: 'studio_animloco_cli', arguments: { subcommand: 'status', port: 8030 } } },
    { jsonrpc: '2.0', id: 4, method: 'tools/call', params: { name: 'studio_animloco_cli', arguments: { subcommand: 'launch' } } },
    { jsonrpc: '2.0', id: 5, method: 'tools/call', params: { name: 'studio_animloco_cli', arguments: { subcommand: 'status', port: 8013 } } },
    { jsonrpc: '2.0', id: 6, method: 'tools/call', params: { name: 'studio_animloco_cli', arguments: { subcommand: 'status', port: 8023 } } },
    { jsonrpc: '2.0', id: 7, method: 'tools/call', params: { name: 'studio_animloco_cli', arguments: { subcommand: 'build-clean-hub', dryRun: true, project: dummyUproj, extraArgs: ['--port', '8017', '--port', '8000'] } } },
    { jsonrpc: '2.0', id: 8, method: 'tools/call', params: { name: 'studio_animloco_cli', arguments: { subcommand: 'build-clean-hub', dryRun: true, project: dummyUproj, extraArgs: ['--port', '8017', '--port', '8013'] } } },
    { jsonrpc: '2.0', id: 9, method: 'tools/call', params: { name: 'studio_animloco_cli', arguments: { subcommand: 'build-clean-hub', dryRun: true, project: dummyUproj, extraArgs: ['--po=8018'] } } },
    { jsonrpc: '2.0', id: 10, method: 'tools/call', params: { name: 'studio_animloco_cli', arguments: { subcommand: 'build-clean-hub', dryRun: true, project: dummyUproj, extraArgs: ['--po', '8000'] } } },
    { jsonrpc: '2.0', id: 11, method: 'tools/call', params: { name: 'studio_animloco_cli', arguments: { subcommand: 'build-clean-hub', dryRun: true, project: dummyUproj, port: 8017, params: { note: '中文参数 > foo.uasset' } } } },
    { jsonrpc: '2.0', id: 12, method: 'tools/call', params: { name: 'studio_read_project_config', arguments: { workspacePath: tmpProj } } },
    { jsonrpc: '2.0', id: 13, method: 'tools/call', params: { name: 'studio_animloco_catalog', arguments: { className: 'AnimLocoControlRigTools' } } },
    { jsonrpc: '2.0', id: 14, method: 'tools/call', params: { name: 'studio_generate_ue_mcp_config', arguments: { channel: 'all', port: 8000 } } },
    { jsonrpc: '2.0', id: 15, method: 'tools/call', params: { name: 'studio_generate_ue_mcp_config', arguments: { channel: 'animloco', port: 8000 } } },
    { jsonrpc: '2.0', id: 16, method: 'tools/call', params: { name: 'studio_generate_ue_mcp_config', arguments: { channel: 'animloco', port: 8013 } } },
  ]);

  const byId = new Map(responses.map((r) => [r.id, r]));
  for (const rejectId of [1, 2, 3, 7, 8, 9, 10, 15]) {
    assert.equal(byId.get(rejectId).result.isError, true, `expected error for id=${rejectId}: ${byId.get(rejectId).result.content[0].text}`);
    assert.match(byId.get(rejectId).result.content[0].text, /8011\.\.8029/);
  }

  assert.equal(byId.get(4).result.isError, true);
  assert.match(byId.get(4).result.content[0].text, /Disallowed/);

  // 8013 and 8023 are accepted by MCP guard (no live UE editor in sandbox, so exitCode is number)
  for (const okId of [5, 6]) {
    assert.equal(byId.get(okId).result.isError, false);
    const statusRes = JSON.parse(byId.get(okId).result.content[0].text);
    assert.equal(statusRes.subcommand, 'status');
    assert.equal(typeof statusRes.exitCode, 'number');
    assert.doesNotMatch(statusRes.stderr || '', /requires exclusive MCP port/i);
  }

  // Non-shell JSON params containing "> foo.uasset" must NOT false-positive
  assert.equal(byId.get(11).result.isError, false, byId.get(11).result.content[0].text);
  const dryRes = JSON.parse(byId.get(11).result.content[0].text);
  assert.equal(dryRes.subcommand, 'build-clean-hub');

  const cfgRes = JSON.parse(byId.get(12).result.content[0].text);
  assert.equal(cfgRes.hasProjectYaml, true);
  assert.equal(cfgRes.resolvedConfig.values.rigor, 'standard');
  assert.equal(cfgRes.codeRoot.codeRoot, 'Source');
  assert.equal(cfgRes.configValidation.ok, true);

  // B9: filtered class count matches matched class only
  const rigCat = JSON.parse(byId.get(13).result.content[0].text);
  assert.equal(rigCat.toolsetClassCount, 1);
  assert.deepEqual(rigCat.toolsets[0].classes, ['AnimLocoControlRigTools']);

  // B10: channel=all with port=8000 keeps agy-ue-animloco on 8017
  const allCfg = JSON.parse(byId.get(14).result.content[0].text);
  assert.equal(allCfg.mcpServers['agy-ue-epic-mcp'].url, 'http://127.0.0.1:8000/mcp');
  assert.equal(allCfg.mcpServers['agy-ue-animloco'].url, 'http://127.0.0.1:8017/mcp');

  // Single-channel animloco with port 8013 succeeds
  assert.equal(byId.get(16).result.isError, false);
  const animCfg = JSON.parse(byId.get(16).result.content[0].text);
  assert.equal(animCfg.mcpServers['agy-ue-animloco'].url, 'http://127.0.0.1:8013/mcp');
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

test('R3: MCP rejects --p abbreviation and narrows studio_animloco_catalog query by class name', async () => {
  const responses = await sendSession([
    { jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name: 'studio_animloco_cli', arguments: { subcommand: 'status', extraArgs: ['--p', '8023'] } } },
    { jsonrpc: '2.0', id: 2, method: 'tools/call', params: { name: 'studio_animloco_cli', arguments: { subcommand: 'status', extraArgs: ['--p', '8000'] } } },
    { jsonrpc: '2.0', id: 3, method: 'tools/call', params: { name: 'studio_animloco_cli', arguments: { subcommand: 'status', extraArgs: ['--p=8000'] } } },
    { jsonrpc: '2.0', id: 4, method: 'tools/call', params: { name: 'studio_animloco_catalog', arguments: { query: 'AnimLocoControlRigTools' } } },
    { jsonrpc: '2.0', id: 5, method: 'tools/call', params: { name: 'studio_animloco_catalog', arguments: { query: 'AnimLocoChooserTools' } } },
  ]);

  const byId = new Map(responses.map((r) => [r.id, r]));
  for (const rejectId of [1, 2, 3]) {
    assert.equal(byId.get(rejectId).result.isError, true, `expected rejection for id=${rejectId}`);
    assert.match(byId.get(rejectId).result.content[0].text, /8011\.\.8029/);
  }

  const rigCat = JSON.parse(byId.get(4).result.content[0].text);
  assert.equal(rigCat.toolsetClassCount, 1);
  assert.equal(rigCat.decoratorCount, 2);
  assert.deepEqual(rigCat.toolsets[0].classes, ['AnimLocoControlRigTools']);

  const chooserCat = JSON.parse(byId.get(5).result.content[0].text);
  assert.equal(chooserCat.toolsetClassCount, 1);
  assert.deepEqual(chooserCat.toolsets[0].classes, ['AnimLocoChooserTools']);
});

test('R4: MCP rejects single-dash -port and -port= flags in extraArgs', async () => {
  const responses = await sendSession([
    { jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name: 'studio_animloco_cli', arguments: { subcommand: 'status', extraArgs: ['-port', '8000'] } } },
    { jsonrpc: '2.0', id: 2, method: 'tools/call', params: { name: 'studio_animloco_cli', arguments: { subcommand: 'status', extraArgs: ['-port=8000'] } } },
  ]);
  const byId = new Map(responses.map((r) => [r.id, r]));
  for (const rejectId of [1, 2]) {
    assert.equal(byId.get(rejectId).result.isError, true, `expected rejection for id=${rejectId}`);
    assert.match(byId.get(rejectId).result.content[0].text, /8011\.\.8029/);
  }
});
