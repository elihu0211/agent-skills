--[[
把專案的 `_brand.yml` 帶進 LaTeX（XeLaTeX）文件（build-quarto-docs 技能）：

- 色票：每個色票一個 `\definecolor{brand-<名稱>}{HTML}{RRGGBB}`，TikZ 樣式（tikz-styles.tex）據以取色；
- 字型：typography 的 base、headings、monospace（CSS 式字型組「英數, 中文」）填進 Pandoc 的
  mainfont／CJKmainfont、sansfont／CJKsansfont、monofont／CJKmonofont，中文粗體指名 <家族> Bold（CJKoptions）。
  文件或設定自己寫了某個欄位就照它的。

Quarto 只把品牌帶進 HTML 與 Typst；LaTeX 文件若各自抄色碼與字型名稱，品牌一改就和簡報、Typst 文件走散。
這個濾鏡在編譯時讀 Quarto 已解析的品牌，所以色碼與字型只有 `_brand.yml` 一份。只在 LaTeX 輸出時動作。
用法：專案根 `_quarto.yml` 的 `filters` 列出本檔路徑（相對專案根），不必複製或連結進 `_extensions/`。
]]

local function hex(css)
  local h = type(css) == "string" and css:match("^#(%x%x%x%x%x%x)$")
  return h and h:upper() or nil
end

-- Quarto 在專案根找品牌檔的位置（依序）；若 `_quarto.yml` 有寫 `brand:` 也會先看它
local BRAND_FILES = { "_brand.yml", "_brand.yaml", "_brand/_brand.yml", "_brand/_brand.yaml" }

local function configured_brand_path(root)
  for _, qname in ipairs({ "_quarto.yml", "_quarto.yaml" }) do
    local qf = io.open(pandoc.path.join({ root, qname }), "r")
    if qf then
      local qtext = qf:read("a")
      qf:close()
      local ok, qmeta = pcall(function()
        return pandoc.read("---\n" .. qtext .. "\n---\n", "markdown").meta
      end)
      if ok and qmeta and qmeta.brand then
        local b = pandoc.utils.stringify(qmeta.brand)
        if b ~= "" then
          return b
        end
      end
    end
  end
  return nil
end

local function brand_file()
  local root = quarto.project.directory
  if not root then
    return nil
  end
  local ref = configured_brand_path(root)
  if ref then
    local f = io.open(pandoc.path.join({ root, table.unpack(pandoc.path.split(ref)) }), "r")
    if f then
      return f
    end
  end
  for _, rel in ipairs(BRAND_FILES) do
    local file = io.open(pandoc.path.join({ root, table.unpack(pandoc.path.split(rel)) }), "r")
    if file then
      return file
    end
  end
  return nil
end

local function palette_names()
  -- 色票名稱只能從檔案取得：quarto.brand 只提供依名稱查色，不能列舉
  local file = brand_file()
  if not file then
    return nil
  end
  local text = file:read("a")
  file:close()
  local meta = pandoc.read("---\n" .. text .. "\n---\n", "markdown").meta
  local palette = meta.color and meta.color.palette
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
    quarto.log.warning("brand-latex：專案根找不到品牌檔（_brand.yml 或 _brand/_brand.yml）的 color.palette，LaTeX 不會有 brand-* 色")
    return
  end
  local lines = { "% brand-latex：_brand.yml 的色票（由 Quarto 濾鏡產生，不手改）" }
  for _, name in ipairs(names) do
    local value = hex(quarto.brand.get_color("light", name))
    if value then
      lines[#lines + 1] = string.format("\\definecolor{brand-%s}{HTML}{%s}", name, value)
    end
  end
  quarto.doc.include_text("in-header", table.concat(lines, "\n"))
end

local function stack(role)
  -- CSS 式字型組 → 名稱清單（去掉引號與空白）；品牌沒寫這個角色就回 nil
  local typography = quarto.brand.get_typography("light", role)
  local family = typography and typography.family
  if type(family) ~= "string" then
    return nil
  end
  local names = {}
  for name in family:gmatch("[^,]+") do
    name = name:gsub("^%s*[\"']?", ""):gsub("[\"']?%s*$", "")
    if name ~= "" then
      names[#names + 1] = name
    end
  end
  return #names > 0 and names or nil
end

local function is_cjk_font(name)
  local low = name:lower()
  return low:find("cjk", 1, true) ~= nil
    or low:find("noto%s+sans%s+tc") ~= nil
    or low:find("noto%s+serif%s+tc") ~= nil
    or low:find("pingfang") ~= nil
    or low:find("jhenghei") ~= nil
    or low:find("yahei") ~= nil
    or low:find("heiti") ~= nil
    or low:find("songti") ~= nil
    or low:find("ming") ~= nil
    or low:find("kaiti") ~= nil
    or low:find("fangsong") ~= nil
end

local function split_stack(names)
  if not names then
    return nil, nil
  end
  local latin = names[1]
  local cjk = nil
  for _, n in ipairs(names) do
    if is_cjk_font(n) then
      cjk = n
      break
    end
  end
  if not cjk then
    cjk = (#names == 2 and names[2]) or names[1]
  end
  return latin, cjk
end

local function set_fonts(meta)
  local base = stack("base")
  if not base then
    return meta
  end
  local head = stack("headings") or base
  local base_latin, base_cjk = split_stack(base)
  local head_latin, head_cjk = split_stack(head)
  local mono_stack = stack("monospace")
  local mono_latin, mono_cjk = split_stack(mono_stack)
  -- 若字型組同時含英數與中文，各自對位；只寫一個字型時共用。
  local fill = {
    mainfont = base_latin,
    CJKmainfont = base_cjk,
    sansfont = head_latin,
    CJKsansfont = head_cjk,
    CJKmonofont = (mono_stack and #mono_stack > 1 and mono_cjk) or base_cjk,
    monofont = mono_latin,
  }
  local filled_cjk = false
  for key, value in pairs(fill) do
    if meta[key] == nil then
      meta[key] = pandoc.MetaString(value)
      filled_cjk = filled_cjk or key:match("^CJK") ~= nil
    end
  end
  -- 中文字型的粗體指名「<家族> Bold」：不指名時 XeTeX 依作業系統挑字重，同一套 Noto Sans CJK 在 macOS 會挑到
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

return {
  {
    Meta = function(meta)
      define_colors()
      return set_fonts(meta)
    end,
  },
}
