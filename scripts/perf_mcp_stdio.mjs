// Same-host Trace investigation using the upstream MCP SDK and perf engine.
import { createRequire } from 'node:module';
import { pathToFileURL } from 'node:url';
import { createHash, randomUUID } from 'node:crypto';
import { createReadStream } from 'node:fs';
import { copyFile, mkdir, stat, realpath, open } from 'node:fs/promises';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { boundEvents } from './perf_mcp_evidence.mjs';

const packageRoot = process.env.PERF_MCP_PACKAGE_ROOT;
const cacheRoot = process.env.PERF_MCP_TRACE_CACHE;
if (!packageRoot || !cacheRoot || !path.isAbsolute(packageRoot) || !path.isAbsolute(cacheRoot)) {
  throw new Error('PERF_MCP_PACKAGE_ROOT and PERF_MCP_TRACE_CACHE must be absolute directories');
}
const require = createRequire(path.join(packageRoot, 'package.json'));
const { z } = require('zod');
const { McpServer } = await import(pathToFileURL(require.resolve('@modelcontextprotocol/sdk/server/mcp.js')));
const { StdioServerTransport } = await import(pathToFileURL(require.resolve('@modelcontextprotocol/sdk/server/stdio.js')));
const { createPerfTools } = await import(pathToFileURL(path.join(packageRoot, 'dist/index.js')));
const names = ['convert_hitrace_to_sqlite', 'identify_chip_model', 'list_indicators', 'query_metrics'];
const perf = createPerfTools({ tools: names, onLog: line => console.error(line) });
const server = new McpServer({ name: 'codrax-harmony-perf', version: '1.0.0' });
// Supply real indicator parameter schemas during tool discovery, rather than
// spending a model round just discovering how to query a known thread window.
const catalogResult = await perf.callTool('list_indicators', { summary_only: false });
if (catalogResult.isError) throw new Error('Performance engine indicator discovery failed');
const catalog = JSON.parse(catalogResult.content.find(part => part.type === 'text').text);
const windowIndicators = catalog.indicators.filter(item =>
  ['cold_launch_hitrace_calltree', 'hiperf_thread_hotpath', 'hiperf_hot_function', 'perf_calltree_in_interval'].includes(item.name));
const queryHint = '\n以下窗口指标的参数已从本服务 list_indicators 取得，查询它们时无需再次列举指标。'
  + '每项 sql_params 中的线程等参数放入 indicator_params[指标名]：'
  + JSON.stringify(windowIndicators.map(({ name, sql_params }) => ({ name, sql_params })))
  + '\nHiTrace布局/测量/构建等同步事件取证优先用cold_launch_hitrace_calltree；它也接受普通帧窗口，不依赖HiPerf。'
  + 'windows传入单个{window_id,start_ms,end_ms}的JSON数组字符串，thread_id使用OS tid。'
  + '不要传output_dir或trace_prefix：连接自动设置并读取本次产物，直接返回hitrace_evidence，无需文件工具。'
  + '其中text是事件路径；ms为含子事件墙钟耗时，self为扣除子事件后的墙钟耗时，均非CPU Running。'
  + '具名根因模式由服务端绑定原打点，返回events及event_id/parent_id，只能引用这些事件；不要自行扩大到整帧或其他机制。'
  + '\n本轮服务完整指标目录已在启动时取得（无需为发现指标重复调用list_indicators）：'
  + JSON.stringify(catalog.indicators.map(({ name, description }) => ({ name, description })))
  + '。只使用实际存在的指标；目录中不支持的取证应说明能力不足，不猜测指标名或以反复试探替代证据。';

function requireCachedDatabase(value) {
  const relative = path.relative(path.resolve(cacheRoot), path.resolve(value));
  if (!relative || relative === '..' || relative.startsWith('..' + path.sep) || path.isAbsolute(relative)
      || path.extname(value).toLowerCase() !== '.db') {
    throw new Error('Use the sqlite_path returned by convert_hitrace_to_sqlite');
  }
}

async function prepareTrace(source) {
  if (!source || !path.isAbsolute(source) || !(await stat(source)).isFile()) {
    throw new Error('A single absolute Trace file path is required');
  }
  const suffix = path.extname(source).toLowerCase();
  if (!['.ftrace', '.htrace', '.systrace', '.sys'].includes(suffix)) {
    throw new Error('Unsupported Trace type; expected ftrace/htrace/systrace/sys');
  }
  const digest = createHash('sha256');
  for await (const chunk of createReadStream(source)) digest.update(chunk);
  const key = digest.digest('hex');
  // Upstream conversion mutates its database; concurrent turns must not share it.
  const directory = path.join(cacheRoot, key, randomUUID());
  await mkdir(directory, { recursive: true });
  const target = path.join(directory, 'source' + suffix);
  await copyFile(source, target);
  const copied = createHash('sha256');
  for await (const chunk of createReadStream(target)) copied.update(chunk);
  if (copied.digest('hex') !== key) throw new Error('Trace changed while preparing the cache; select it again');
  return target;
}

function threadIdentity(sqlitePath, tid) {
  requireCachedDatabase(sqlitePath);
  const database = new DatabaseSync(sqlitePath, { readOnly: true });
  try {
    const query = database.prepare('SELECT t.id AS thread_row_id,t.tid AS os_tid,t.name AS thread_name,'
      + 'p.pid AS process_id,p.name AS process_name,t.start_ts,t.end_ts '
      + 'FROM thread t LEFT JOIN process p ON t.ipid=p.id WHERE t.tid=? ORDER BY t.id LIMIT 65');
    query.setReadBigInts(true);
    const rows = query.all(tid);
    return { status: 'ready', os_tid: tid, timestamp_unit: 'ns', truncated: rows.length > 64,
      matches: rows.slice(0, 64).map(row => ({ ...row,
        thread_name: row.thread_name?.trim(), process_name: row.process_name?.trim() })),
      scope: '仅表示此文件线程元数据中的匹配；多份文件匹配不能据此唯一选源，不是根因结论。' };
  } finally { database.close(); }
}

const HITRACE_INDICATOR = 'cold_launch_hitrace_calltree';
async function prepareHitraceQuery(args) {
  if (!args.indicators?.includes(HITRACE_INDICATOR)) return null;
  requireCachedDatabase(args.sqlite_path);
  if (args.indicators.length !== 1) throw new Error('Query the HiTrace frame tree separately');
  if (args.iterate?.length) throw new Error('HiTrace frame queries do not accept iteration overrides');
  const parameters = args.indicator_params?.[HITRACE_INDICATOR] || {};
  if (parameters.output_dir || parameters.trace_prefix) throw new Error('HiTrace output location is assigned by this connection');
  const windows = typeof parameters.windows === 'string' ? JSON.parse(parameters.windows) : parameters.windows;
  if (!Array.isArray(windows) || windows.length !== 1) throw new Error('A single selected frame window is required');
  const window = windows[0];
  if (!window || !/^[A-Za-z0-9_-]{1,64}$/.test(window.window_id)
      || !Number.isFinite(window.start_ms) || !Number.isFinite(window.end_ms)
      || window.start_ms < 0 || window.end_ms <= window.start_ms
      || window.start_ms !== args.start_ms || window.end_ms !== args.end_ms
      || !Number.isSafeInteger(parameters.thread_id) || parameters.thread_id <= 0) {
    throw new Error('Invalid HiTrace frame window or OS tid');
  }
  const output = path.join(path.dirname(args.sqlite_path), 'hitrace-' + randomUUID());
  await mkdir(output);
  return { output, window, evidenceScope: parameters._evidence_scope, args: { ...args, indicator_params: { [HITRACE_INDICATOR]: {
    windows: JSON.stringify(windows), thread_id: parameters.thread_id,
    output_dir: output, max_lines: 160, gap_margin_ms: 1,
  } } } };
}

async function readHitraceArtifact(filename, directory, byteLimit = 12 * 1024) {
  const root = await realpath(directory);
  const resolved = await realpath(filename);
  const relative = path.relative(root, resolved);
  if (!relative || relative.startsWith('..') || path.isAbsolute(relative) || path.extname(resolved) !== '.txt') {
    throw new Error('HiTrace artifact is outside this query output');
  }
  const handle = await open(resolved, 'r');
  try {
    const info = await handle.stat();
    if (!info.isFile()) throw new Error('HiTrace artifact is not a regular file');
    const buffer = Buffer.alloc(byteLimit);
    const { bytesRead } = await handle.read(buffer, 0, byteLimit, 0);
    const truncated = info.size > bytesRead;
    const text = new TextDecoder().decode(buffer.subarray(0, bytesRead), { stream: truncated });
    return { text, truncated, read_bytes: bytesRead, total_bytes: info.size };
  } finally { await handle.close(); }
}

function hitraceHotspots(text) {
  // Project the upstream text's existing numeric fields; do not infer causes or
  // recalculate times. Continuation lines are part of the same event path.
  const records = [];
  let record = '';
  const tail = /^(.*) \| c=([0-9]+) ms=([0-9.eE+-]+) self=([0-9.eE+-]+) pct=([^\s]+)$/s;
  const bounded = (value, limit) => new TextDecoder().decode(Buffer.from(value).subarray(0, limit), { stream: true });
  for (const raw of text.split('\n')) {
    const line = raw.trim();
    if (line.startsWith('root > ')) record = line;
    else if (line.startsWith('> ') && record) record += ' > ' + line.slice(2);
    else continue;
    const match = record.match(tail);
    if (!match) continue;
    const eventPath = match[1];
    records.push({ name: bounded(eventPath.split(' > ').at(-1), 400),
      path: bounded(eventPath, 1200), path_truncated: Buffer.byteLength(eventPath) > 1200,
      count: Number(match[2]), ms: Number(match[3]), self_ms: Number(match[4]) });
    record = '';
  }
  return records.sort((a, b) => b.self_ms - a.self_ms).slice(0, 6);
}

async function inlineHitraceResult(result, query) {
  if (result.isError) return result;
  const part = result.content?.find(item => item.type === 'text');
  if (!part) throw new Error('HiTrace query returned no structured result');
  const payload = JSON.parse(part.text);
  if (query.evidenceScope && !payload.errors?.length) {
    return { ...result, content: [{ type: 'text', text: JSON.stringify({
      hitrace_evidence: boundEvents(query.args.sqlite_path, query.evidenceScope) }) }] };
  }
  const indicator = payload.indicators?.[HITRACE_INDICATOR];
  const windows = indicator?.data?.windows;
  if (!Array.isArray(windows) || windows.length !== 1 || windows[0].window_id !== query.window.window_id) {
    if (payload.errors?.length) return result;
    throw new Error('HiTrace query did not return the selected window');
  }
  const summary = windows[0];
  const artifact = await readHitraceArtifact(summary.tree_txt_path, query.output, 256 * 1024);
  const bytes = Buffer.from(artifact.text);
  const preview = { ...artifact, text: new TextDecoder().decode(bytes.subarray(0, 8192), { stream: bytes.length > 8192 }),
    truncated: artifact.truncated || bytes.length > 8192 };
  const { tree_path, tree_txt_path, ...metrics } = summary;
  indicator.data = { windows: [metrics] };
  payload.hitrace_evidence = { indicator: HITRACE_INDICATOR, window: query.window,
    status: summary.total_spans > 0 ? 'ready' : 'empty',
    os_tid: query.args.indicator_params[HITRACE_INDICATOR].thread_id, ...preview,
    hotspots: hitraceHotspots(artifact.text), hotspots_scope: '仅对已返回路径按上游self值排序，不表示全部事件或新根因',
    coverage: preview.truncated || summary.coverage !== 'full' ? 'partial' : 'full',
    semantics: '同步事件路径；ms为包含子事件的墙钟耗时，self为自身墙钟耗时，不能相加或当作CPU时间；上游total_samples在此为事件路径计数，非HiPerf采样。未打点部分未知，不修改报告根因及影响统计。' };
  part.text = JSON.stringify(payload);
  return result;
}

for (const definition of perf.definitions) {
  const note = definition.name === 'convert_hitrace_to_sqlite'
    ? '\n仅接收单个授权 Trace；自动复制到专用缓存，关闭周边日志及 pcap 扫描。不要提供 log_dir/pcap_dir。'
      + '判定候选文件是否包含某个OS线程时传入lookup_thread_id，转换结果同时返回thread_lookup（应用/线程名、进程号与原始纳秒范围）。'
      + '这是元数据识别，不需要帧窗口，也无需再调用性能指标、芯片识别或指标目录；两份都匹配时必须如实报告不唯一。'
    : definition.name === 'query_metrics' ? queryHint : '';
  const inputSchema = definition.name === 'convert_hitrace_to_sqlite'
    ? definition.inputSchema.extend({ lookup_thread_id: z.number().int().positive().max(2147483647).optional()
      .describe('可选：只查此OS tid的线程/进程元数据，随转换返回，不能用采样指标是否有数据代替线程存在性。') })
    : definition.inputSchema;
  server.registerTool(definition.name, { description: definition.description + note,
    inputSchema }, async arguments_ => {
    try {
      let args = { ...arguments_ };
      if (definition.name === 'convert_hitrace_to_sqlite') {
        if (args.log_dir || args.pcap_dir) throw new Error('This connection supports Trace-only investigation');
        args = { trace_path: await prepareTrace(args.trace_path), defer_log_import: true, defer_pcap_import: true };
      }
      if (args.sqlite_path) requireCachedDatabase(args.sqlite_path);
      const hitrace = definition.name === 'query_metrics' ? await prepareHitraceQuery(args) : null;
      let result = await perf.callTool(definition.name, hitrace ? hitrace.args : args);
      if (hitrace) result = await inlineHitraceResult(result, hitrace);
      if (definition.name === 'convert_hitrace_to_sqlite' && arguments_.lookup_thread_id && !result.isError) {
        const part = result.content.find(item => item.type === 'text');
        if (!part) throw new Error('Conversion returned no metadata');
        const data = JSON.parse(part.text);
        if (!data.sqlite_path || data.error) throw new Error('Conversion did not produce a database');
        data.thread_lookup = threadIdentity(data.sqlite_path, arguments_.lookup_thread_id);
        part.text = JSON.stringify(data, (_key, value) => typeof value === 'bigint' ? value.toString() : value);
      }
      return result;
    } catch (error) {
      return { isError: true, content: [{ type: 'text', text: error.message }] };
    }
  });
}
async function close() { await perf.dispose(); await server.close(); }
process.once('SIGINT', () => { void close(); });
process.once('SIGTERM', () => { void close(); });
await server.connect(new StdioServerTransport());
