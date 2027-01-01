--[[
把專案的品牌檔帶進 LaTeX 文件（build-quarto-docs 技能）：

- 色票：每個色票一個 `\definecolor{brand-<名稱>}{HTML}{RRGGBB}`，TikZ 樣式（tikz-styles.tex）據以取色；
- 字型：typography 的 base、headings、monospace（CSS 式字型組「英數, 中文」）填進 Pandoc 的
  mainfont／CJKmainfont、sansfont／CJKsansfont、monofont／CJKmonofont，中文粗體指名 <家族> Bold（CJKoptions）。
  文件或設定自己寫了某個欄位就照它的。

Quarto 只把品牌帶進 HTML 與 Typst；LaTeX 文件若各自抄色碼與字型名稱，品牌一改就和簡報、Typst 文件走散。
這個濾鏡在編譯時讀 Quarto 已解析的品牌（quarto.brand，需要 Quarto 1.7 以上），所以色碼與字型只有品牌檔一份。
只在 LaTeX 輸出時動作。規則寫在 references/brand.md，doctor.py 與 brand-source 檢查用同一套（scripts/lint/brand.py）。
用法：專案根 `_quarto.yml` 的 `filters` 列出本檔路徑（相對專案根），不必複製或連結進 `_extensions/`。
]]

-- 與 scripts/_brand_common.py 的 BRAND_FILENAMES、GENERIC_FONTS 相同（tests/test_brand.py 比對）
local BRAND_FILES = { "_brand.yml", "_brand.yaml", "_brand/_brand.yml", "_brand/_brand.yaml" }
local GENERIC_FONTS = {
  "serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui", "math", "emoji", "fangsong",
  "ui-serif", "ui-sans-serif", "ui-monospace", "ui-rounded",
}
local GENERIC = {}
for _, name in ipairs(GENERIC_FONTS) do
  GENERIC[name] = true
end

local function hex(css)
  -- #RRGGBB 或 CSS 的縮寫 #RGB（每一位重複一次）；其他寫法回 nil
  if type(css) ~= "string" then
    return nil
  end
  local long = css:match("^#(%x%x%x%x%x%x)$")
  if long then
    return long:upper()
  end
  local r, g, b = css:match("^#(%x)(%x)(%x)$")
  return r and (r .. r .. g .. g .. b .. b):upper() or nil
end

local function read_yaml(path)
  local file = io.open(path, "r")
  if not file then
    return nil
  end
  local text = file:read("a")
  file:close()
  local ok, doc = pcall(pandoc.read, "---\n" .. text .. "\n---\n", "markdown")
  return ok and doc.meta or nil
end

local function brand_path(root)
  -- 找法同 Quarto：_quarto.yml 頂層的 brand，再來是 project.brand（路徑，或 {light, dark} 的 light）；
  -- brand: false 是不用品牌；都沒寫就是專案根的預設檔名。內嵌在設定裡的品牌定義不支援。
  local config = read_yaml(pandoc.path.join({ root, "_quarto.yml" }))
    or read_yaml(pandoc.path.join({ root, "_quarto.yaml" }))
    or {}
  local candidates = { config.brand, config.project and config.project.brand }
  for i = 1, 2 do
    local value = candidates[i]
    if value == false then
      return nil
    end
    if value ~= nil and value ~= true then
      local path = pandoc.utils.type(value) == "table" and value.light or value
      return path and pandoc.path.join({ root, pandoc.utils.stringify(path) }) or nil
    end
  end
  for _, rel in ipairs(BRAND_FILES) do
    local path = pandoc.path.join({ root, table.unpack(pandoc.path.split(rel)) })
    local file = io.open(path, "r")
    if file then
      file:close()
      return path
    end
  end
  return nil
end

local function palette_names()
  -- 色票名稱只能從檔案取得：quarto.brand 只提供依名稱查色，不能列舉
  local root = quarto.project.directory
  local path = root and brand_path(root)
  local meta = path and read_yaml(path)
  local palette = meta and meta.color and meta.color.palette
  if not palette then
    return nil
  end
  local names = {}
  for name in pairs(palette) do
    names[#names + 1] = name
  end
  table.sort(names)
  return names
end

local function define_colors()
  local names = palette_names()
  if not names then
    quarto.log.warning("brand-latex：找不到品牌檔的 color.palette（_brand.yml，或 _quarto.yml 的 brand），LaTeX 不會有 brand-* 色")
    return
  end
  local lines = { "% brand-latex：品牌檔的色票（由 Quarto 濾鏡產生，不手改）" }
  for _, name in ipairs(names) do
    local css = quarto.brand.get_color("light", name)
    local value = hex(css)
    if value then
      lines[#lines + 1] = string.format("\\definecolor{brand-%s}{HTML}{%s}", name, value)
    else
      -- 不默默略過：TikZ 樣式之後只會說「缺這個色票」，看不出是值的寫法不對
      quarto.log.warning(string.format(
        "brand-latex：色票 %s 的值 %s 不是 #RRGGBB 或 #RGB，LaTeX 不會有 brand-%s", name, tostring(css), name))
    end
  end
  quarto.doc.include_text("in-header", table.concat(lines, "\n"))
end

local function stack(role)
  -- CSS 式字型組 → 名稱清單（去掉引號、空白與 serif 這類通用家族）；品牌沒寫這個角色就回 nil
  local typography = quarto.brand.get_typography("light", role)
  local family = typography and typography.family
  if type(family) ~= "string" then
    return nil
  end
  local names = {}
  for name in family:gmatch("[^,]+") do
    name = name:gsub("^%s*[\"']?", ""):gsub("[\"']?%s*$", "")
    if name ~= "" and not GENERIC[name:lower()] then
      names[#names + 1] = name
    end
  end
  return #names > 0 and names or nil
end

local function split(names)
  -- 第一個是英數字型、第二個是中文字型，只寫一個就兩者都用它；之後的不用：LaTeX 沒有 CSS 的逐字後備
  return names[1], names[2] or names[1]
end

local function set_fonts(meta)
  local base = stack("base")
  if not base then
    return meta
  end
  local head = stack("headings") or base
  local mono = stack("monospace")
  local fill = {}
  fill.mainfont, fill.CJKmainfont = split(base)
  fill.sansfont, fill.CJKsansfont = split(head)
  if mono then
    fill.monofont = mono[1]
  end
  -- 等寬字型組只寫一個時，程式碼裡的中文用正文的中文字型
  fill.CJKmonofont = (mono and mono[2]) or fill.CJKmainfont
  local filled_cjk = false
  for key, value in pairs(fill) do
    if meta[key] == nil then
      meta[key] = pandoc.MetaString(value)
      filled_cjk = filled_cjk or key:match("^CJK") ~= nil
    end
  end
  -- 中文字型的粗體指名「<家族> Bold」：不指名時 XeTeX 自己挑粗體字重，同一套 Noto Sans CJK 在 macOS 會挑到
  -- Black。Quarto 的範本只認一個 CJKoptions（套到全部中文字型），`*` 由 fontspec 換成各自的家族名稱，不寫字型名。
  if filled_cjk and meta.CJKoptions == nil then
    meta.CJKoptions = pandoc.MetaList({ pandoc.MetaString("BoldFont=* Bold") })
  end
  -- 字型組只寫一個時，英數也用那套中文字型，英數的粗體同樣指名 Bold（否則英數的粗體一樣會被挑成 Black）；
  -- 英數另寫一套字型的，照它自己的字重選擇，不動
  local single = { mainfontoptions = { base, "mainfont" }, sansfontoptions = { head, "sansfont" } }
  for key, spec in pairs(single) do
    local names, field = spec[1], spec[2]
    if #names == 1 and meta[key] == nil and pandoc.utils.stringify(meta[field] or "") == names[1] then
      meta[key] = pandoc.MetaList({ pandoc.MetaString("BoldFont=* Bold") })
    end
  end
  return meta
end

if not quarto.doc.is_format("latex") then
  return {}
end

local DEFAULT_DOC_LABELS = {
  types = {
    business = "業務規格",
    architecture = "系統架構",
    manual = "使用手冊",
    runbook = "維運手冊",
    report = "評估與驗收報告",
    paper = "學術論文",
    spec = "規格與附錄",
    reference = "總覽參考",
    techreport = "技術報告",
    guide = "操作指南",
  },
  status = {
    active = "現行",
    draft = "草稿",
    deprecated = "已停用",
  },
  cover = {
    author = "作者",
    updated = "修訂日期",
    version = "版次",
    status = "狀態",
    ["report-kind"] = "技術報告 Technical Report",
    ["report-no"] = "報告編號",
  },
  toc = {
    contents = "目錄",
    figures = "圖目錄",
    tables = "表目錄",
  },
  page = {
    prefix = "第",
    suffix = "頁",
  },
  floats = {
    figure = "圖",
    table = "表",
    algorithm = "演算法",
    ["algorithm-list"] = "演算法目錄",
    ["alg-in"] = "輸入",
    ["alg-out"] = "輸出",
    proposition = "命題",
    lemma = "引理",
    theorem = "定理",
    ["section-prefix"] = "第",
  },
  conjunctions = {
    range = "至",
    pair = "與",
    middle = "、",
    last = "與",
  },
}

local DEFAULT_INLINE_CODE = {
  enabled = true,
  ["min-length"] = 18,
}

local DEFAULT_LAYOUT = {
  parindent = "2em",
  parskip = "3pt",
  ["head-rule"] = "0.4pt",
  ["foot-rule"] = "0.4pt",
  ["cover-rule"] = "2.4pt",
  emergencystretch = "3em",
  ["cover-style"] = "classic",
}

local COVER_STYLES = { classic = true, lines = true, display = true, spec = true }

local function meta_text(meta, key)
  local val = meta and meta[key]
  return val and pandoc.utils.stringify(val) or ""
end

local function table_get(tbl, key)
  if type(tbl) ~= "table" and pandoc.utils.type(tbl) ~= "table" then
    return nil
  end
  return tbl[key]
end

local function merge_str_map(defaults, override)
  local out = {}
  for k, v in pairs(defaults) do
    out[k] = v
  end
  if override and pandoc.utils.type(override) == "table" then
    for k, v in pairs(override) do
      if v ~= nil then
        out[k] = pandoc.utils.stringify(v)
      end
    end
  end
  return out
end

local function latex_escape(s)
  if s == "" then
    return ""
  end
  local map = {
    ["\\"] = "\\textbackslash{}",
    ["&"] = "\\&",
    ["%"] = "\\%",
    ["$"] = "\\$",
    ["#"] = "\\#",
    ["_"] = "\\_",
    ["{"] = "\\{",
    ["}"] = "\\}",
    ["~"] = "\\textasciitilde{}",
    ["^"] = "\\textasciicircum{}",
  }
  return (s:gsub("[\\&%%$#_{}~^]", map))
end

local function safe_dimen(val, fallback)
  if type(val) ~= "string" then
    return fallback
  end
  if val:match("^%d+%.?%d*%a+$") then
    return val
  end
  return fallback
end

local inline_code_cfg = {
  enabled = DEFAULT_INLINE_CODE.enabled,
  min_length = DEFAULT_INLINE_CODE["min-length"],
}

local function define_doc_meta(meta)
  local tpl = meta["doc-template"]
  local labels_cfg = table_get(tpl, "labels")
  local types_map = merge_str_map(DEFAULT_DOC_LABELS.types, table_get(labels_cfg, "types"))
  local status_map = merge_str_map(DEFAULT_DOC_LABELS.status, table_get(labels_cfg, "status"))
  local cover_map = merge_str_map(DEFAULT_DOC_LABELS.cover, table_get(labels_cfg, "cover"))
  local toc_map = merge_str_map(DEFAULT_DOC_LABELS.toc, table_get(labels_cfg, "toc"))
  local page_map = merge_str_map(DEFAULT_DOC_LABELS.page, table_get(labels_cfg, "page"))
  local floats_map = merge_str_map(DEFAULT_DOC_LABELS.floats, table_get(labels_cfg, "floats"))
  local conj_map = merge_str_map(DEFAULT_DOC_LABELS.conjunctions, table_get(labels_cfg, "conjunctions"))

  local code_cfg = table_get(tpl, "inline-code")
  if code_cfg then
    if code_cfg.enabled == false then
      inline_code_cfg.enabled = false
    elseif code_cfg.enabled == true then
      inline_code_cfg.enabled = true
    end
    local min_len = tonumber(meta_text(code_cfg, "min-length"))
    if min_len and min_len > 0 then
      inline_code_cfg.min_length = math.floor(min_len)
    end
  end

  local layout_map = merge_str_map(DEFAULT_LAYOUT, table_get(tpl, "layout"))

  -- 現代版型（lines、display、spec）的內文不縮排首行、以段距分段；doc-template.layout 自己寫了就照它的
  if layout_map["cover-style"] == "lines" or layout_map["cover-style"] == "display" or layout_map["cover-style"] == "spec" then
    local own = table_get(tpl, "layout")
    layout_map.parindent = table_get(own, "parindent") and layout_map.parindent or "0pt"
    layout_map.parskip = table_get(own, "parskip") and layout_map.parskip or "6pt"
  end

  local org = meta_text(meta, "org")
  if org == "" then
    org = meta_text(meta, "organization")
  end
  if org == "" and tpl then
    org = meta_text(tpl, "org")
  end

  local kind_raw = meta_text(meta, "type")
  local status_raw = meta_text(meta, "status")
  local fields = {
    { "Title", meta_text(meta, "title") },
    { "Subtitle", meta_text(meta, "subtitle") },
    { "Author", meta_text(meta, "author") },
    { "Org", org },
    { "Kind", types_map[kind_raw] or "" },
    { "Version", meta_text(meta, "version") },
    { "Updated", meta_text(meta, "updated") },
    { "Status", status_map[status_raw] or status_raw },
    { "StatusNotable", status_raw ~= "active" and (status_map[status_raw] or status_raw) or "" },
  }

  local lines = { "% brand-latex：集中配置與 frontmatter 文件資訊（由 Quarto 濾鏡產生，不手改）" }
  for _, pair in ipairs(fields) do
    lines[#lines + 1] = string.format("\\def\\bqdDoc%s{%s}", pair[1], latex_escape(pair[2]))
  end

  local label_defs = {
    { "CoverAuthor", cover_map.author },
    { "CoverUpdated", cover_map.updated },
    { "CoverVersion", cover_map.version },
    { "CoverStatus", cover_map.status },
    { "CoverReportKind", cover_map["report-kind"] },
    { "CoverReportNo", cover_map["report-no"] },
    { "TocContents", toc_map.contents },
    { "TocFigures", toc_map.figures },
    { "TocTables", toc_map.tables },
    { "PagePrefix", page_map.prefix },
    { "PageSuffix", page_map.suffix },
    { "LabelFigure", floats_map.figure },
    { "LabelTable", floats_map.table },
    { "LabelAlgorithm", floats_map.algorithm },
    { "LabelAlgorithmList", floats_map["algorithm-list"] },
    { "LabelAlgIn", floats_map["alg-in"] },
    { "LabelAlgOut", floats_map["alg-out"] },
    { "LabelProposition", floats_map.proposition },
    { "LabelLemma", floats_map.lemma },
    { "LabelTheorem", floats_map.theorem },
    { "LabelSectionPrefix", floats_map["section-prefix"] },
    { "ConjRange", conj_map.range },
    { "ConjPair", conj_map.pair },
    { "ConjMiddle", conj_map.middle },
    { "ConjLast", conj_map.last },
  }
  for _, pair in ipairs(label_defs) do
    lines[#lines + 1] = string.format("\\def\\bqd%s{%s}", pair[1], latex_escape(pair[2]))
  end

  local dimen_defs = {
    { "ParIndent", safe_dimen(layout_map.parindent, DEFAULT_LAYOUT.parindent) },
    { "ParSkip", safe_dimen(layout_map.parskip, DEFAULT_LAYOUT.parskip) },
    { "HeadRuleWidth", safe_dimen(layout_map["head-rule"], DEFAULT_LAYOUT["head-rule"]) },
    { "FootRuleWidth", safe_dimen(layout_map["foot-rule"], DEFAULT_LAYOUT["foot-rule"]) },
    { "CoverRuleWidth", safe_dimen(layout_map["cover-rule"], DEFAULT_LAYOUT["cover-rule"]) },
    { "EmergencyStretch", safe_dimen(layout_map.emergencystretch, DEFAULT_LAYOUT.emergencystretch) },
  }
  for _, pair in ipairs(dimen_defs) do
    lines[#lines + 1] = string.format("\\def\\bqd%s{%s}", pair[1], pair[2])
  end

  local style = layout_map["cover-style"]
  if not COVER_STYLES[style] then
    quarto.log.warning("brand-latex：cover-style 只有 classic、lines、display、spec，「" .. style .. "」改用 classic")
    style = "classic"
  end
  lines[#lines + 1] = string.format("\\def\\bqdCoverStyle{%s}", style)

  quarto.doc.include_text("in-header", table.concat(lines, "\n"))
end

local function bold_table_head(tbl)
  if not tbl.head or not tbl.head.rows then
    return tbl
  end
  for _, row in ipairs(tbl.head.rows) do
    for _, cell in ipairs(row.cells) do
      cell.contents = cell.contents:map(function(block)
        if (block.t == "Plain" or block.t == "Para") and #block.content > 0 then
          if not (#block.content == 1 and block.content[1].t == "Strong") then
            block.content = pandoc.Inlines({ pandoc.Strong(block.content) })
          end
        end
        return block
      end)
    end
  end
  return tbl
end

local function wrap_inline_code(el)
  if not inline_code_cfg.enabled then
    return nil
  end
  local text = el.text
  -- 長路徑或識別碼在狹窄表格欄內無法自然斷行時容易溢到紙外；
  -- 在 /、_、.、- 後插入 \allowbreak{}，保留 \texttt 字型與特殊字元跳脫。
  if #text < inline_code_cfg.min_length or not text:find("[/_%.%-]") then
    return nil
  end
  local escaped = latex_escape(text)
  escaped = escaped:gsub("/", "/\\allowbreak{}")
  escaped = escaped:gsub("\\_", "\\_\\allowbreak{}")
  escaped = escaped:gsub("%.", ".\\allowbreak{}")
  escaped = escaped:gsub("%-", "-\\allowbreak{}")
  return pandoc.RawInline("latex", "\\texttt{" .. escaped .. "}")
end

-- 分兩階段執行：Meta 先寫出 doc-template 設定，Code / Table 才讀得到覆寫值
return {
  {
    Meta = function(meta)
      define_colors()
      define_doc_meta(meta)
      return set_fonts(meta)
    end,
  },
  {
    Code = wrap_inline_code,
    Table = bold_table_head,
  },
}
