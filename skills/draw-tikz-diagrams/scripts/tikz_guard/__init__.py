"""tikz-guard 的實作，命令列入口是 ../check.py。

依職責分成：source（從 .qmd／.tex 抽圖與放行註記）、toolchain（找 TeX 與 Quarto、跑子行程）、
quarto（取專案的 LaTeX 前置）、context（一組共用前置的編譯環境）、build（整批編譯）、measure（從 PDF 量圖形與字）、
cache（量測快取）、scene（把圖形分成節點、外框、標籤、連線與箭頭）、rules（規則與門檻）。
"""
