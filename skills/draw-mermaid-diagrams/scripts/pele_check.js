// 以 Pele 解析圖表。用法：node pele_check.js <pele IIFE 打包檔> [--layout]；stdin 是區塊字串陣列，
// stdout 是 {failures, sizes}。--layout 另以 Pele 排版，sizes 回報每個區塊的 viewBox（不需要瀏覽器）。
"use strict";
const fs = require("fs");
const vm = require("vm");

const quiet = () => {};
const context = { console: { log: quiet, info: quiet, warn: quiet, error: quiet, debug: quiet } };
vm.createContext(context);
vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), context);

const layout = process.argv[3] === "--layout";
const failures = [];
const sizes = [];
JSON.parse(fs.readFileSync(0, "utf8")).forEach((text, index) => {
  try {
    context.pele.parse(text);
    if (layout) {
      const viewBox = /viewBox="[^"]*"/.exec(context.pele.render(text).svg);
      if (viewBox) sizes.push({ index, viewBox: viewBox[0] });
    }
  } catch (error) {
    const lines = String(error.message).split("\n");
    const message = lines.length > 1 ? `${lines[0]} ${lines[lines.length - 1]}` : lines[0];
    failures.push({ index, line: error.line || 0, message: message.slice(0, 200) });
  }
});
process.stdout.write(JSON.stringify({ failures, sizes }));
