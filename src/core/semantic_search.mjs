import { DatabaseSync } from 'node:sqlite';
import { gisIntents } from './semantic_search_catalog.mjs';

const stopWords = new Set('a an and are as at by can do does for from how i in into is it of on or pro arcgis the to use using want what tool tools which with would you 一个 如何 什么 怎么 能否 哪个 工具 我想 需要 用 在 是 了 的 将 从 到 和 与'.split(' '));
const chinese = new Intl.Segmenter('zh', { granularity: 'word' });
const han = /\p{Script=Han}/u;
const unique = items => [...new Set(items)];
const normal = value => value.normalize('NFKC')
  .replace(/([a-z0-9])([A-Z])/g, '$1 $2').replace(/([A-Z])([A-Z][a-z])/g, '$1 $2')
  .toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
const rawTerms = value => normal(value).split(' ').filter(term => term && !stopWords.has(term));
const stem = term => {
  if (term.length <= 4 || han.test(term)) return term;
  if (term.endsWith('ies')) return term.slice(0, -3) + 'y';
  if (/[^s]s$/.test(term) && !term.endsWith('ss')) return term.slice(0, -1);
  const base = term.replace(/(?:ing|ed)$/, '');
  return base !== term && /([bcdgmnprt])\1$/.test(base) ? base.slice(0, -1) : base;
};
const tokens = value => unique(rawTerms(value).flatMap(term => han.test(term)
  ? [term, ...[...chinese.segment(term)].map(item => item.segment)]
  : [term, stem(term)]).filter(term => term && !stopWords.has(term)));
const ioTypes = {
  vector: 'vector feature shapefile 矢量 要素',
  raster: 'raster grid pixel cell imagery image dem 栅格 影像 像元 数字高程',
  polygon: 'polygon boundary parcel 面要素 多边形 边界 地块 区域',
  point: 'point station sample 点 样点 点位 站点',
  line: 'line polyline segment 线段 线要素 线型',
  table: 'table csv xlsx records table 表格 属性表 数据表',
  field: 'field column 字段 属性 列',
  crs: 'crs wkid epsg datum coordinates 投影 坐标 基准',
  geodatabase: 'geodatabase gdb filegdb 数据库 地理数据库',
  layout: 'layout pdf print map 布局 图件 图幅 地图',
  elevation: 'terrain surface dem 三维 高程 地形',
  network: 'network routing 网络 路网',
  statistics: 'statistics mean median count 统计 均值 计数',
  workflow: 'workflow batch process script 工作流 批量 脚本',
};
const displayName = id => id.replace(/_[a-z0-9]+$/i, '')
  .replace(/([a-z0-9])([A-Z])/g, '$1 $2').replace(/([A-Z])([A-Z][a-z])/g, '$1 $2');
const exactPhrase = (text, part) => part && (' ' + text + ' ').includes(' ' + part + ' ');
const semanticToken = key => 'gisintent' + key;
// A few intents are typically described by what the data should do, without
// mentioning the operation name. Require corroborating terms for those cases.
const relationships = {
  multiring: [/同心|concentric/, /米|范围|distance|ring/],
  intersect: [/重叠|共同覆盖|\boverlap(?:ping|s)?\b/, /地块|面|地段|\bpolygon/],
  identity: [/保留输入|retain.*input|preserve.*input/, /属性|attributes/, /叠加|相交|overlap/],
  spatialjoin: [/点|point/, /所在|归属|inherit/, /街道|区域|polygon|attributes/],
  append: [/装载|追加|load/, /已有|现有|existing/],
  summarizewithin: [/边界内|区域内|\bwithin\b/, /多少|统计|count|\bper\b/],
  xytable: [/经纬度|纬经度|\bxy\b|longitude|latitude/, /成点|转点|点要素|to points|point features/],
  topology: [/缝隙|重叠|\bgaps?\b/, /验证|错误|validate|topology/],
  zonalstats: [/按行政区|多边形|区域|zones?|polygon/, /栅格|像元|raster|pixel/, /均值|极值|mean|median|summar/],
  extractvalues: [/提取|extract|sample/, /点|孔口|井口|point/, /像元|栅格|\bdem\b|raster/],
  summarystats: [/属性表|数据表|records?|attributes|table/, /标准差|平均|分组|standard deviation|mean|group/],
  select: [/空间筛选|选择|select/, /距离|相交|距离内|\bwithin\b|intersect/],
  split: [/拆分|分割|分开|break|separate/, /按.*字段|每.*值|field|group/],
  projectraster: [/重投影|坐标|投影|coordinate|\bcrs\b/, /栅格|像元|raster|pixel/, /重采样|转换|change|resampl|project/],
  polygonize: [/面|polygon/, /闭合|closed/, /边界线|boundar|line/],
  randompoints: [/随机|random|scatter/, /点|站|locations|points/],
  rastercond: [/空值|无数据|no ?data/, /置|替换|replace|set|mask/],
  visibility: [/看见|可见|seen|visible|lookout/, /观察点|塔|viewpoint|lookout|tower/],
  costpath: [/最小成本|最低成本|least cost|optimal/, /路径|廊道|path|\bline\b/],
  schema: [/检查|inspect|只读/, /字段|数据集|fields|dataset/, /域|规则|domains|rules/],
};

const groups = gisIntents.map(([key, vocabulary, tools, capabilities = '']) => {
  const [types, synonyms] = vocabulary.split('|');
  const aliases = rawTerms(synonyms);
  return { key, types: types.split(' '), aliases, terms: unique(aliases.flatMap(term => [term, stem(term)])),
    tools: tools.split(' ').filter(Boolean), capabilities: capabilities.split(' ').filter(Boolean) };
});
const aliasFrequency = new Map();
for (const group of groups) for (const term of group.terms) aliasFrequency.set(term, (aliasFrequency.get(term) ?? 0) + 1);

const byTool = new Map(), byCapability = new Map();
function associate(entries, ids, group) {
  ids.forEach((id, rank) => {
    const key = id.toLowerCase();
    if (!entries.has(key)) entries.set(key, { id, associations: [] });
    entries.get(key).associations.push({ group, rank });
  });
}
for (const group of groups) {
  associate(byTool, group.tools, group);
  associate(byCapability, group.capabilities, group);
}

export const searchVocabulary = Object.freeze({ intentCount: groups.length, offlineToolCount: byTool.size });

function row(kind, id, description, known, installed, phrases = []) {
  const associations = known?.associations ?? [];
  const ioTags = unique(associations.flatMap(({ group }) => group.types));
  const aliases = unique([...associations.flatMap(({ group }) => group.terms), ...phrases.flatMap(tokens)]);
  const title = kind === 'geoprocessing' ? displayName(id) : id;
  return { id, kind, title, description: description || [title, ...aliases.filter(term => han.test(term)).slice(0, 3)].join(' / '),
    aliases, associations, ioTags, phrases: phrases.map(normal), ...(kind === 'geoprocessing' && { installed }) };
}

function queryTerms(query) {
  const text = normal(query);
  const all = new Set(tokens(query));
  const phraseStrength = new Map();
  for (const { key, terms } of groups) {
    const matches = terms.filter(term => han.test(term) ? text.includes(term) : all.has(term));
    for (const term of matches) all.add(term);
    const relation = relationships[key]?.every(pattern => pattern.test(text)) ? 6 : 0;
    if (matches.length || relation) {
      const score = matches.reduce((total, term) => total + (han.test(term) ? Math.min(4, term.length) : 1.45)
        / Math.sqrt(aliasFrequency.get(term)), relation);
      phraseStrength.set(key, score);
    }
  }
  const desiredTypes = new Set(Object.entries(ioTypes).filter(([, variants]) =>
    rawTerms(variants).some(term => han.test(term) ? term.length > 1 && text.includes(term) : all.has(term))).map(([type]) => type));
  const intents = [...phraseStrength].sort((a, b) => b[1] - a[1]).slice(0, 12);
  const terms = unique([...intents.map(([key]) => semanticToken(key)), ...all]).slice(0, 64);
  return { text, terms, phraseStrength, desiredTypes };
}

export class SemanticSearch {
  constructor() {
    this.db = new DatabaseSync(':memory:');
    this.db.exec("CREATE VIRTUAL TABLE search_docs USING fts5(title, aliases, io, description, tokenize='unicode61 remove_diacritics 2')");
    this.insert = this.db.prepare('INSERT INTO search_docs(rowid, title, aliases, io, description) VALUES (?, ?, ?, ?, ?)');
    this.find = this.db.prepare('SELECT rowid, bm25(search_docs, 6.0, 2.8, 0.45, 0.85) AS relevance ' +
      'FROM search_docs WHERE search_docs MATCH ? ORDER BY relevance, rowid LIMIT 240');
  }

  index(capabilities, installed) {
    const installedNames = new Map((installed ?? []).map(id => [id.toLowerCase(), id]));
    const tools = new Map([...byTool].map(([key, value]) => [key, value.id]));
    for (const [key, name] of installedNames) tools.set(key, name);
    const rows = [
      ...capabilities.map(entry => row(entry.recipe ? 'recipe' : 'capability', entry.id, entry.description,
        byCapability.get(entry.id.toLowerCase()), undefined, entry.aliases)),
      ...[...tools].map(([key, name]) => row('geoprocessing', name, null, byTool.get(key), installed === null ? null : installedNames.has(key))),
    ];
    this.db.exec('BEGIN');
    try {
      this.db.exec('DELETE FROM search_docs');
      rows.forEach((item, index) => this.insert.run(index + 1, tokens(item.id + ' ' + item.title).join(' '),
        [...item.aliases, ...item.associations.map(({ group }) => semanticToken(group.key))].join(' '),
        item.ioTags.join(' '), tokens(item.description).join(' ')));
      this.db.exec('COMMIT');
    } catch (error) {
      this.db.exec('ROLLBACK');
      throw error;
    }
    this.rows = rows;
  }

  search(query) {
    const { text, terms, phraseStrength, desiredTypes } = queryTerms(query);
    if (!terms.length) return [];
    const expression = terms.map(term => '"' + term + '"').join(' OR ');
    return this.find.all(expression).map(({ rowid, relevance }) => {
      const { title, aliases, associations, phrases, ...item } = this.rows[rowid - 1];
      const exact = normal(item.id) === text || normal(title) === text || phrases.includes(text);
      const phrase = exactPhrase(text, normal(title)) || phrases.some(alias =>
        han.test(alias) ? text.includes(alias) : exactPhrase(text, alias));
      const intent = Math.max(0, ...associations.map(({ group, rank }) =>
        (phraseStrength.get(group.key) ?? 0) * Math.max(0.43, 1 - 0.16 * rank)));
      const io = item.ioTags.filter(type => desiredTypes.has(type)).length;
      const score = (exact ? 150 : phrase ? 20 : 0) + intent * 7 + io * 1.1
        + (item.installed === true ? 0.65 : 0) + Math.log1p(-relevance) * 4;
      return { ...item, score: Math.round(score * 10000) / 10000 };
    }).sort((a, b) => b.score - a.score || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
  }

  close() {
    this.db.close();
  }
}
