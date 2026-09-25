# -*- coding: utf-8 -*-
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt


OUT_DIR = Path(r"D:\pythonstrategy\patent_revision")
DOCX_OUT = OUT_DIR / "专利说明书_修订版.docx"


def set_font(run, name="宋体", size=10.5, bold=False):
    run.font.name = name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)
    run._element.rPr.rFonts.set(qn("w:ascii"), "Times New Roman")
    run._element.rPr.rFonts.set(qn("w:hAnsi"), "Times New Roman")
    run.font.size = Pt(size)
    run.bold = bold


def add_p(doc, text="", style=None, align=None, first_line=True):
    p = doc.add_paragraph(style=style)
    if align is not None:
        p.alignment = align
    if first_line:
        p.paragraph_format.first_line_indent = Cm(0.74)
    p.paragraph_format.line_spacing = 1.25
    p.paragraph_format.space_after = Pt(4)
    if text:
        r = p.add_run(text)
        set_font(r)
    return p


def add_heading(doc, text, level=1):
    p = doc.add_paragraph()
    p.style = f"Heading {level}"
    p.paragraph_format.first_line_indent = None
    p.paragraph_format.space_before = Pt(8 if level == 1 else 5)
    p.paragraph_format.space_after = Pt(5)
    r = p.add_run(text)
    set_font(r, size=14 if level == 1 else 12, bold=True)
    return p


def set_cell_text(cell, text, bold=False, align=WD_ALIGN_PARAGRAPH.CENTER):
    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
    cell.text = ""
    p = cell.paragraphs[0]
    p.alignment = align
    p.paragraph_format.space_after = Pt(0)
    run = p.add_run(text)
    set_font(run, size=9.5, bold=bold)


def set_table_borders(table):
    tbl = table._tbl
    tbl_pr = tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        tag = OxmlElement(f"w:{edge}")
        tag.set(qn("w:val"), "single")
        tag.set(qn("w:sz"), "6")
        tag.set(qn("w:space"), "0")
        tag.set(qn("w:color"), "000000")
        borders.append(tag)
    tbl_pr.append(borders)


def write_svg(name, width, height, body):
    path = OUT_DIR / name
    svg = f'''<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="{width}mm" height="{height}mm" viewBox="0 0 {width} {height}">
  <defs>
    <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="4" markerHeight="4" orient="auto-start-reverse">
      <path d="M 0 0 L 10 5 L 0 10" fill="none" stroke="#000" stroke-width="1"/>
    </marker>
    <style>
      .box {{ fill: none; stroke: #000; stroke-width: 0.5; }}
      .line {{ fill: none; stroke: #000; stroke-width: 0.45; }}
      .dash {{ fill: none; stroke: #000; stroke-width: 0.4; stroke-dasharray: 2 1.5; }}
      .txt {{ font-family: SimSun, "Microsoft YaHei", sans-serif; font-size: 3.2px; fill: #000; }}
      .small {{ font-family: SimSun, "Microsoft YaHei", sans-serif; font-size: 2.7px; fill: #000; }}
      .num {{ font-family: "Times New Roman", SimSun, serif; font-size: 3.2px; font-weight: bold; fill: #000; }}
      .title {{ font-family: SimSun, "Microsoft YaHei", sans-serif; font-size: 4.2px; font-weight: bold; fill: #000; }}
    </style>
  </defs>
{body}
</svg>
'''
    path.write_text(svg, encoding="utf-8")
    return path


def build_svgs():
    write_svg(
        "patent_fig1_overall_修订版.svg",
        170,
        120,
        r'''
  <text x="82" y="8" text-anchor="middle" class="title">图1 微流控前处理芯片总体结构示意图</text>
  <rect x="12" y="16" width="146" height="82" class="box"/>
  <text x="18" y="23" class="num">100</text><text x="29" y="23" class="txt">芯片基体</text>
  <rect x="22" y="36" width="22" height="28" class="box"/><text x="30" y="33" class="num">1</text><text x="24" y="72" class="small">前过滤/富集</text>
  <rect x="55" y="36" width="22" height="28" class="box"/><text x="63" y="33" class="num">2</text><text x="58" y="72" class="small">裂解腔</text>
  <rect x="88" y="36" width="22" height="28" class="box"/><text x="96" y="33" class="num">3</text><text x="90" y="72" class="small">抑制剂去除</text>
  <rect x="121" y="36" width="22" height="28" class="box"/><text x="129" y="33" class="num">4</text><text x="118" y="72" class="small">洗脱/反应混合</text>
  <rect x="128" y="86" width="24" height="8" class="box"/><text x="138" y="83" class="num">5</text><text x="124" y="103" class="small">dPCR对接端口</text>
  <line x1="44" y1="50" x2="55" y2="50" class="line" marker-end="url(#arrow)"/>
  <line x1="77" y1="50" x2="88" y2="50" class="line" marker-end="url(#arrow)"/>
  <line x1="110" y1="50" x2="121" y2="50" class="line" marker-end="url(#arrow)"/>
  <path d="M143 50 C154 50 154 90 152 90" class="line" marker-end="url(#arrow)"/>
  <line x1="15" y1="50" x2="22" y2="50" class="line" marker-end="url(#arrow)"/>
  <text x="4" y="51" class="small">样本入口101</text>
  <text x="12" y="112" class="small">1:前过滤与病原体富集区；2:裂解区；3:抑制剂去除与核酸纯化区；4:洗脱及RT-dPCR反应液混合区；5:对接端口。</text>
''',
    )
    write_svg(
        "patent_fig2_zone12_修订版.svg",
        170,
        125,
        r'''
  <text x="85" y="8" text-anchor="middle" class="title">图2 第一区域与第二区域结构示意图</text>
  <rect x="10" y="16" width="150" height="42" class="box"/><text x="13" y="21" class="num">1</text><text x="23" y="21" class="txt">第一区域</text>
  <rect x="18" y="30" width="18" height="10" class="box"/><text x="20" y="28" class="num">101</text><text x="17" y="46" class="small">样本入口</text>
  <rect x="48" y="26" width="28" height="18" class="box"/><text x="58" y="24" class="num">11</text><text x="49" y="49" class="small">微柱阵列</text>
  <g>
    <circle cx="53" cy="30" r="0.9" class="line"/><circle cx="58" cy="30" r="0.9" class="line"/><circle cx="63" cy="30" r="0.9" class="line"/><circle cx="68" cy="30" r="0.9" class="line"/>
    <circle cx="55.5" cy="35" r="0.9" class="line"/><circle cx="60.5" cy="35" r="0.9" class="line"/><circle cx="65.5" cy="35" r="0.9" class="line"/><circle cx="70.5" cy="35" r="0.9" class="line"/>
    <circle cx="53" cy="40" r="0.9" class="line"/><circle cx="58" cy="40" r="0.9" class="line"/><circle cx="63" cy="40" r="0.9" class="line"/><circle cx="68" cy="40" r="0.9" class="line"/>
  </g>
  <rect x="90" y="26" width="28" height="18" class="box"/><text x="100" y="24" class="num">12</text><text x="88" y="49" class="small">多孔膜/捕获层</text>
  <line x1="36" y1="35" x2="48" y2="35" class="line" marker-end="url(#arrow)"/>
  <line x1="76" y1="35" x2="90" y2="35" class="line" marker-end="url(#arrow)"/>
  <line x1="118" y1="35" x2="139" y2="35" class="line" marker-end="url(#arrow)"/>
  <rect x="139" y="30" width="16" height="10" class="box"/><text x="141" y="28" class="num">13</text><text x="136" y="46" class="small">第一废液腔</text>
  <path d="M147 54 C126 62 116 55 107 44" class="dash" marker-end="url(#arrow)"/><text x="120" y="62" class="small">14 反向冲洗流路</text>
  <rect x="10" y="72" width="150" height="42" class="box"/><text x="13" y="77" class="num">2</text><text x="23" y="77" class="txt">第二区域</text>
  <rect x="32" y="86" width="58" height="18" class="box"/><text x="57" y="84" class="num">21</text><text x="42" y="98" class="small">双模式/热辅助裂解腔</text>
  <rect x="46" y="106" width="30" height="4" class="box"/><text x="51" y="117" class="small">23 加热模块</text>
  <rect x="97" y="86" width="32" height="18" class="box"/><text x="108" y="84" class="num">22</text><text x="102" y="98" class="small">PZT</text>
  <circle cx="45" cy="91" r="1.1" class="line"/><circle cx="53" cy="95" r="0.9" class="line"/><circle cx="63" cy="91" r="1.2" class="line"/><circle cx="73" cy="96" r="1" class="line"/>
  <text x="33" y="82" class="small">24 裂解微珠</text>
  <line x1="61" y1="58" x2="61" y2="72" class="line" marker-end="url(#arrow)"/>
  <line x1="90" y1="95" x2="97" y2="95" class="line" marker-end="url(#arrow)"/>
  <line x1="129" y1="95" x2="154" y2="95" class="line" marker-end="url(#arrow)"/><text x="138" y="91" class="small">至第三区域</text>
  <text x="15" y="122" class="small">第一区域通过物理截留和/或吸附捕获富集病原体；第二区域通过化学裂解剂、裂解微珠、PZT及加热模块释放核酸。</text>
''',
    )
    write_svg(
        "patent_fig3_zone345_修订版.svg",
        170,
        120,
        r'''
  <text x="85" y="8" text-anchor="middle" class="title">图3 第三区域、第四区域及第五区域结构示意图</text>
  <rect x="10" y="16" width="150" height="34" class="box"/><text x="13" y="21" class="num">3</text><text x="23" y="21" class="txt">第三区域</text>
  <rect x="24" y="29" width="34" height="12" class="box"/><text x="37" y="27" class="num">31</text><text x="27" y="38" class="small">壳聚糖通道</text>
  <rect x="75" y="29" width="30" height="12" class="box"/><text x="86" y="27" class="num">32</text><text x="77" y="38" class="small">SiO₂ SPE膜</text>
  <rect x="123" y="29" width="23" height="12" class="box"/><text x="130" y="27" class="num">33</text><text x="119" y="46" class="small">第二废液腔</text>
  <line x1="58" y1="35" x2="75" y2="35" class="line" marker-end="url(#arrow)"/>
  <line x1="105" y1="35" x2="123" y2="35" class="line" marker-end="url(#arrow)"/>
  <rect x="10" y="58" width="150" height="24" class="box"/><text x="13" y="63" class="num">4</text><text x="23" y="63" class="txt">第四区域</text>
  <rect x="25" y="68" width="24" height="8" class="box"/><text x="26" y="67" class="num">41</text><text x="25" y="80" class="small">洗脱液入口</text>
  <rect x="64" y="68" width="30" height="8" class="box"/><text x="66" y="67" class="num">42</text><text x="61" y="80" class="small">RT-dPCR母液入口</text>
  <path d="M108 72 h8 v-4 h8 v8 h8 v-8 h8 v8 h8" class="line"/><text x="119" y="67" class="num">43</text><text x="116" y="80" class="small">微混合器</text>
  <line x1="49" y1="72" x2="108" y2="72" class="line" marker-end="url(#arrow)"/>
  <line x1="94" y1="72" x2="108" y2="72" class="line" marker-end="url(#arrow)"/>
  <rect x="10" y="90" width="150" height="22" class="box"/><text x="13" y="95" class="num">5</text><text x="23" y="95" class="txt">第五区域</text>
  <rect x="34" y="100" width="25" height="7" class="box"/><text x="39" y="99" class="num">51</text><text x="32" y="111" class="small">鲁尔接口</text>
  <rect x="75" y="100" width="25" height="7" class="box"/><text x="80" y="99" class="num">52</text><text x="69" y="111" class="small">平口密封接口</text>
  <rect x="116" y="100" width="25" height="7" class="box"/><text x="121" y="99" class="num">53</text><text x="111" y="111" class="small">内建微滴发生器</text>
  <line x1="148" y1="72" x2="148" y2="101" class="line" marker-end="url(#arrow)"/>
  <text x="15" y="117" class="small">第三区域完成抑制剂去除和核酸纯化，第四区域完成洗脱液与RT-dPCR反应液混合，第五区域与下游dPCR平台对接。</text>
''',
    )
    write_svg(
        "patent_fig4_comparison_修订版.svg",
        170,
        135,
        r'''
  <text x="85" y="8" text-anchor="middle" class="title">图4 传统方法与本发明方法流程对比图</text>
  <rect x="12" y="18" width="66" height="94" class="box"/><text x="26" y="25" class="txt">传统手工法</text><text x="47" y="25" class="small">60-120 min</text>
  <rect x="24" y="33" width="42" height="8" class="box"/><text x="32" y="38" class="small">称重/稀释</text>
  <rect x="24" y="45" width="42" height="8" class="box"/><text x="33" y="50" class="small">离心去渣</text>
  <rect x="24" y="57" width="42" height="8" class="box"/><text x="31" y="62" class="small">转移/裂解</text>
  <rect x="24" y="69" width="42" height="8" class="box"/><text x="32" y="74" class="small">柱纯化洗涤</text>
  <rect x="24" y="81" width="42" height="8" class="box"/><text x="31" y="86" class="small">洗脱/配液</text>
  <rect x="24" y="93" width="42" height="8" class="box"/><text x="32" y="98" class="small">手动上机</text>
  <line x1="45" y1="41" x2="45" y2="45" class="line" marker-end="url(#arrow)"/>
  <line x1="45" y1="53" x2="45" y2="57" class="line" marker-end="url(#arrow)"/>
  <line x1="45" y1="65" x2="45" y2="69" class="line" marker-end="url(#arrow)"/>
  <line x1="45" y1="77" x2="45" y2="81" class="line" marker-end="url(#arrow)"/>
  <line x1="45" y1="89" x2="45" y2="93" class="line" marker-end="url(#arrow)"/>
  <rect x="92" y="18" width="66" height="94" class="box"/><text x="109" y="25" class="txt">本发明方法</text><text x="130" y="25" class="small">≤30 min</text>
  <rect x="104" y="33" width="42" height="8" class="box"/><text x="117" y="38" class="small">上样</text>
  <rect x="104" y="45" width="42" height="8" class="box"/><text x="111" y="50" class="small">1 过滤富集</text>
  <rect x="104" y="57" width="42" height="8" class="box"/><text x="111" y="62" class="small">2 裂解释放</text>
  <rect x="104" y="69" width="42" height="8" class="box"/><text x="109" y="74" class="small">3 去抑制/纯化</text>
  <rect x="104" y="81" width="42" height="8" class="box"/><text x="111" y="86" class="small">4 混合反应液</text>
  <rect x="104" y="93" width="42" height="8" class="box"/><text x="113" y="98" class="small">5 封闭对接</text>
  <line x1="125" y1="41" x2="125" y2="45" class="line" marker-end="url(#arrow)"/>
  <line x1="125" y1="53" x2="125" y2="57" class="line" marker-end="url(#arrow)"/>
  <line x1="125" y1="65" x2="125" y2="69" class="line" marker-end="url(#arrow)"/>
  <line x1="125" y1="77" x2="125" y2="81" class="line" marker-end="url(#arrow)"/>
  <line x1="125" y1="89" x2="125" y2="93" class="line" marker-end="url(#arrow)"/>
  <rect x="22" y="118" width="126" height="10" class="box"/>
  <text x="25" y="124" class="small">对比结果：本发明减少开盖转移步骤，降低交叉污染风险，并通过多级抑制剂去除提升粪便样本dPCR适配性。</text>
''',
    )


def build_docx():
    doc = Document()
    sec = doc.sections[0]
    sec.top_margin = Cm(2.54)
    sec.bottom_margin = Cm(2.54)
    sec.left_margin = Cm(2.8)
    sec.right_margin = Cm(2.8)

    styles = doc.styles
    styles["Normal"].font.name = "宋体"
    styles["Normal"]._element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")
    styles["Normal"].font.size = Pt(10.5)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run("一、说明书")
    set_font(r, size=16, bold=True)

    add_heading(doc, "发明名称", 1)
    add_p(doc, "一种用于粪便样本中腹泻病原体核酸检测的集成化微流控前处理芯片及其与数字PCR的联用方法")

    add_heading(doc, "技术领域", 1)
    add_p(doc, "本发明属于微流控芯片与分子诊断技术交叉领域，具体涉及一种将粪便临床样本的颗粒过滤、病原体富集、核酸裂解释放、PCR抑制剂多级去除、核酸纯化、反转录数字PCR或数字PCR反应液配制集成于单一微流控芯片中的装置及其使用方法。本发明尤其适用于含胆盐、多酚、腐殖酸、多糖、血红素等PCR抑制剂的复杂粪便基质中腹泻相关病毒和细菌的同步前处理与核酸制备。")

    add_heading(doc, "背景技术", 1)
    add_p(doc, "感染性腹泻是重要的公共卫生问题。传统粪便病原体检测依赖细菌培养、抗原检测或常规核酸检测，存在耗时长、灵敏度受限或前处理依赖人工等不足。数字PCR通过将反应体系分割为大量独立微反应单元，可实现靶标核酸绝对定量，且在一定程度上优于实时荧光定量PCR对抑制剂的耐受性。")
    add_p(doc, "然而，将数字PCR应用于粪便样本中腹泻病原体检测时，仍存在四个技术瓶颈：第一，前处理步骤繁琐，通常包括称重、稀释、离心、裂解、柱纯化、多次洗涤、洗脱、浓度测定和反应体系配制等多个步骤；第二，粪便中胆盐、多酚、腐殖酸、多糖、血红素等抑制剂组成复杂，通用核酸提取试剂盒的去除效率不稳定；第三，提取产物向数字PCR体系转移时需要反复开盖和移液，增加气溶胶交叉污染风险；第四，现有微流控核酸检测芯片多针对血液、尿液、拭子洗脱液等相对洁净样本设计，缺少面向粪便基质和数字PCR封闭对接的集成化方案。")
    add_p(doc, "因此，本领域需要一种能够对粪便样本进行集成化、封闭化和自动化前处理，并能够与商品化数字PCR平台对接的技术方案。")

    add_heading(doc, "发明内容", 1)
    add_heading(doc, "发明目的", 2)
    add_p(doc, "本发明旨在提供一种用于粪便样本中腹泻病原体核酸检测的集成化微流控前处理芯片及其与数字PCR的联用方法，以解决现有技术中粪便样本前处理步骤繁琐、PCR抑制剂去除不稳定、RNA病毒检测链条不完整以及与数字PCR对接需要人工转移的问题。")

    add_heading(doc, "技术方案", 2)
    add_p(doc, "本发明提供一种微流控前处理芯片，其在单一芯片基体上依流体流动方向设置第一区域、第二区域、第三区域、第四区域和第五区域。各区域通过微通道和阀控结构连通，样本入口、试剂预储池、废液储腔和对接端口均采用密封膜、单向阀、隔膜阀或疏水排气膜形成封闭流路。")
    add_p(doc, "第一区域为样本前过滤与病原体富集区，包含微柱阵列预过滤器以及位于其下游的多孔膜/捕获层富集结构。微柱阵列用于截留食物残渣、未消化纤维素颗粒等大颗粒杂质；多孔膜/捕获层通过物理截留、表面吸附和/或亲和捕获方式富集细菌和病毒颗粒。对于病毒颗粒，所述多孔膜可带有电正性聚合物、壳聚糖、聚乙烯亚胺、抗体、适配体或凝集素捕获层，以避免仅依赖孔径截留造成的富集不足。")
    add_p(doc, "第二区域为裂解区，包含裂解腔、化学裂解剂、机械裂解用微珠、压电陶瓷振荡器和加热模块。化学裂解剂包括异硫氰酸胍和蛋白酶K；机械裂解用微珠为氧化锆微珠、二氧化硅微珠、玻璃微珠或其组合。压电陶瓷振荡器驱动裂解微珠振荡，并配合60-70°C加热以释放细菌、DNA病毒和RNA病毒的核酸。")
    add_p(doc, "第三区域为抑制剂去除与核酸纯化区，包含壳聚糖修饰微通道和二氧化硅基固相萃取膜。壳聚糖修饰微通道用于通过静电吸附、氢键作用和疏水相互作用去除胆盐、多酚和腐殖酸类抑制剂；二氧化硅基固相萃取膜用于在离液盐和醇类条件下结合核酸，并经洗涤和干燥去除残留抑制剂。所述二氧化硅基固相萃取膜可为硅胶膜、二氧化硅修饰玻璃纤维膜或二氧化硅纳米颗粒固定化多孔膜。")
    add_p(doc, "第四区域为核酸洗脱与数字PCR反应液混合区，包含洗脱液入口、数字PCR或反转录数字PCR反应母液入口和蛇形微混合通道。对于RNA病原体，所述反应母液包含逆转录酶、DNA聚合酶、dNTP、反应缓冲液、RNase抑制剂以及特异性引物和荧光探针；对于DNA病原体，所述反应母液可不含逆转录酶。")
    add_p(doc, "第五区域为数字PCR芯片对接端口，选自标准鲁尔接头、平口密封对接面或芯片内建微滴发生器。所述对接端口用于将混合后的反应液直接导入商品化微滴数字PCR芯片、纳米井数字PCR芯片或芯片内建微滴发生单元。")
    add_p(doc, "本发明还提供一种使用上述芯片进行粪便样本中腹泻病原体数字PCR绝对定量检测的方法，包括样本注入、过滤富集、反向冲洗、裂解释放、抑制剂去除、核酸纯化、洗脱混合以及封闭对接数字PCR平台的步骤。裂解缓冲液、洗涤液、洗脱液和数字PCR或反转录数字PCR反应母液优选预封装于芯片或配套封闭试剂盒中，并由外部气压泵、注射泵或膜片泵按预设时序释放。")

    add_heading(doc, "有益效果", 2)
    for item in [
        "集成化程度高：将粪便样本过滤、富集、裂解、抑制剂去除、核酸纯化和反应液混合集成于单一芯片。",
        "抑制剂去除针对性强：壳聚糖修饰通道与二氧化硅基固相萃取膜协同去除胆盐、多酚、腐殖酸、多糖和血红素等抑制剂。",
        "兼容DNA和RNA病原体：通过在反应母液中配置逆转录酶和RNase抑制剂，可用于RNA病毒的RT-dPCR检测；也可用于DNA病原体的dPCR检测。",
        "降低污染风险：样本入口、试剂预储池、废液储腔和对接端口形成封闭流路，减少开盖转移导致的气溶胶污染。",
        "平台兼容性强：可通过鲁尔接口、平口密封接口或芯片内建微滴发生器对接不同数字PCR平台。",
    ]:
        add_p(doc, item)

    add_heading(doc, "附图说明", 1)
    for text in [
        "图1为微流控前处理芯片总体结构示意图，其中100为芯片基体，101为样本入口，1为第一区域，2为第二区域，3为第三区域，4为第四区域，5为第五区域。",
        "图2为第一区域和第二区域结构示意图，其中11为微柱阵列，12为多孔膜/捕获层，13为第一废液腔，14为反向冲洗流路，21为裂解腔，22为压电陶瓷振荡器，23为加热模块，24为裂解微珠。",
        "图3为第三区域、第四区域和第五区域结构示意图，其中31为壳聚糖修饰通道，32为二氧化硅基固相萃取膜，33为第二废液腔，41为洗脱液入口，42为数字PCR或反转录数字PCR反应母液入口，43为蛇形微混合器，51为鲁尔接口，52为平口密封接口，53为芯片内建微滴发生器。",
        "图4为传统手工方法与本发明方法流程对比图。",
    ]:
        add_p(doc, text)

    add_heading(doc, "具体实施方式", 1)
    add_heading(doc, "实施例1：微流控前处理芯片的制备", 2)
    add_p(doc, "采用环烯烃共聚物COC作为芯片基材，通过CNC加工、热压复制、注塑成型或激光加工形成微通道和腔室结构。芯片外形尺寸可为70-80 mm × 20-30 mm × 2-5 mm，优选为75 mm × 25 mm × 3 mm。")
    add_p(doc, "第一区域中，微柱阵列的微柱直径为60-100 μm，相邻微柱间距为40-60 μm，排数为8-12排。多孔膜/捕获层采用PCTE膜、AAO膜、电正性改性膜、壳聚糖改性膜或亲和捕获膜，孔径或等效分离尺度根据待富集对象选择为0.02-0.45 μm。")
    add_p(doc, "第二区域中，裂解腔容积为100-200 μL，预装异硫氰酸胍4-6 M、蛋白酶K 0.2-1.0 mg/mL以及氧化锆微珠和/或二氧化硅微珠。PZT工作频率为20-50 kHz，振幅为5-20 μm，加热模块维持60-70°C。")
    add_p(doc, "第三区域中，壳聚糖修饰通道宽度为400-600 μm、深度为150-250 μm、蛇形展开长度为15-30 mm。通道内壁经氧等离子体或紫外臭氧活化、APTES硅烷化和戊二醛交联后接枝壳聚糖。二氧化硅基固相萃取膜采用硅胶膜、二氧化硅修饰玻璃纤维膜或二氧化硅纳米颗粒固定化膜。")
    add_p(doc, "第四区域中，洗脱液与数字PCR或反转录数字PCR反应母液在蛇形微混合通道中混合。蛇形微混合通道的弯道数为10-15个，通道截面为150-250 μm × 150-250 μm。第五区域中设置鲁尔接口、平口密封接口或流动聚焦微滴发生器。")
    add_p(doc, "芯片或配套封闭试剂盒中预封装裂解缓冲液、结合液、洗涤液、洗脱液和数字PCR或反转录数字PCR反应母液。样本入口、试剂储池出口和废液储腔均可设置穿刺密封膜、单向阀、隔膜阀和疏水排气膜，以维持封闭体系。")

    add_heading(doc, "实施例2：粪便样本中腹泻病原体的数字PCR检测", 2)
    add_p(doc, "将50-200 mg粪便样本与0.5-2.0 mL PBS或等渗稀释缓冲液混合制成悬液，取100-300 μL注入第一区域。外部气压泵以20-100 mbar压力驱动流体流动，使样本依次流经微柱阵列和多孔膜/捕获层。完成富集后，从多孔膜下游侧逆向注入30-100 μL裂解缓冲液，将富集的病原体带入第二区域。")
    add_p(doc, "在第二区域中，将裂解腔维持在60-70°C并孵育8-15分钟，同时启动PZT振荡2-5分钟。随后引入醇类结合液，使裂解液进入第三区域并依次通过壳聚糖修饰通道和二氧化硅基固相萃取膜。核酸结合后，以70%乙醇洗涤1-2次，并空气干燥30-60秒。")
    add_p(doc, "从第四区域注入20-40 μL洗脱液洗脱核酸，并与等体积2×数字PCR或2×反转录数字PCR反应母液混合。混合反应液经第五区域导入微滴数字PCR芯片、纳米井数字PCR芯片或芯片内建微滴发生器，完成后续分隔、扩增和荧光信号读取。")
    add_p(doc, "在示例验证中，使用内控质粒或外源RNA内控评价抑制剂残留，并以阳性参考品、阴性参考品和空白对照确认检测体系有效。对于RNA病毒靶标，采用一步法RT-dPCR反应体系；对于细菌和DNA病毒靶标，采用dPCR反应体系。")

    table = doc.add_table(rows=1, cols=5)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    hdr = table.rows[0].cells
    for i, h in enumerate(["检测对象", "靶标类型", "推荐反应体系", "主要前处理重点", "备注"]):
        set_cell_text(hdr[i], h, bold=True)
    rows = [
        ["轮状病毒、诺如病毒、星状病毒、札如病毒", "RNA", "一步法RT-dPCR", "病毒吸附/亲和富集、RNase抑制", "需逆转录酶"],
        ["腺病毒40/41型", "DNA", "dPCR", "颗粒富集、裂解释放", "可与细菌靶标同panel"],
        ["沙门氏菌、志贺氏菌、弯曲菌、艰难梭菌等", "DNA", "dPCR", "机械+化学+热辅助裂解", "可设置内控判断抑制"],
    ]
    for row in rows:
        cells = table.add_row().cells
        for i, value in enumerate(row):
            set_cell_text(cells[i], value, align=WD_ALIGN_PARAGRAPH.LEFT if i in (0, 3, 4) else WD_ALIGN_PARAGRAPH.CENTER)
    set_table_borders(table)

    add_heading(doc, "工业实用性", 1)
    add_p(doc, "本发明的微流控前处理芯片可采用高分子材料注塑成型、热压复制或层压键合工艺批量生产。配套控制单元可集成气泵或注射泵、温度控制器和频率发生器，适用于基层医疗机构、疾控中心、现场流行病学调查、口岸卫生检疫等场景。")

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run("二、权利要求书")
    set_font(r, size=16, bold=True)

    claims = [
        "1. 一种用于粪便样本中腹泻病原体核酸检测的微流控前处理芯片，其特征在于，包括芯片基体以及设置于所述芯片基体上的第一区域、第二区域、第三区域、第四区域和第五区域；所述第一区域为样本前过滤与病原体富集区，包含微柱阵列预过滤器和多孔膜/捕获层富集结构；所述第二区域为裂解区，包含裂解腔、化学裂解剂、机械裂解用微珠、压电陶瓷振荡器和加热模块；所述第三区域为抑制剂去除与核酸纯化区，包含壳聚糖修饰微通道和二氧化硅基固相萃取膜；所述第四区域为核酸洗脱与数字PCR或反转录数字PCR反应液混合区；所述第五区域为数字PCR芯片对接端口；其中，所述第一区域至第五区域通过微通道依次连通，并与样本入口、试剂预储池和废液储腔共同形成封闭流路。",
        "2. 根据权利要求1所述的微流控前处理芯片，其特征在于，所述微柱阵列预过滤器的微柱直径为60-100 μm，相邻微柱间距为40-60 μm，排列方式为六边形交错排列，排数为8-12排。",
        "3. 根据权利要求1所述的微流控前处理芯片，其特征在于，所述多孔膜/捕获层富集结构包括PCTE膜、AAO膜、电正性改性膜、壳聚糖改性膜、抗体捕获膜、适配体捕获膜或凝集素捕获膜中的至少一种，并通过物理截留、表面吸附或亲和捕获方式富集细菌和/或病毒颗粒。",
        "4. 根据权利要求3所述的微流控前处理芯片，其特征在于，所述第一区域还包含第一废液腔和反向冲洗流路，所述反向冲洗流路用于从多孔膜/捕获层富集结构的下游侧逆向注入裂解缓冲液，将富集的病原体带入第二区域。",
        "5. 根据权利要求1所述的微流控前处理芯片，其特征在于，所述化学裂解剂包含异硫氰酸胍4-6 M和蛋白酶K 0.2-1.0 mg/mL，所述机械裂解用微珠为氧化锆微珠、二氧化硅微珠、玻璃微珠或其组合，微珠粒径范围为100-600 μm。",
        "6. 根据权利要求1或5所述的微流控前处理芯片，其特征在于，所述压电陶瓷振荡器的工作频率为20-50 kHz，振幅为5-20 μm；所述加热模块的预设温度为60-70°C。",
        "7. 根据权利要求1所述的微流控前处理芯片，其特征在于，所述壳聚糖修饰微通道的内壁共价键合有脱乙酰度大于85%的壳聚糖层，通道截面尺寸为宽度400-600 μm、深度150-250 μm，蛇形展开长度为15-30 mm。",
        "8. 根据权利要求7所述的微流控前处理芯片，其特征在于，所述壳聚糖修饰微通道通过等离子体或紫外臭氧活化、APTES硅烷化以及戊二醛交联将壳聚糖固定于微通道内壁。",
        "9. 根据权利要求1所述的微流控前处理芯片，其特征在于，所述二氧化硅基固相萃取膜为硅胶膜、二氧化硅修饰玻璃纤维膜或二氧化硅纳米颗粒固定化多孔膜，且所述第三区域下游设置有第二废液腔、至少一个洗涤液入口和至少一个洗脱液入口。",
        "10. 根据权利要求1所述的微流控前处理芯片，其特征在于，所述第四区域中的蛇形微混合通道采用方波形或之字形蛇形结构，弯道数为10-15个，通道截面为150-250 μm × 150-250 μm。",
        "11. 根据权利要求1所述的微流控前处理芯片，其特征在于，所述第四区域的反应母液入口与数字PCR反应母液储池或反转录数字PCR反应母液储池连通；当待检测靶标包含RNA病原体时，所述反转录数字PCR反应母液包含逆转录酶、DNA聚合酶、dNTP、反应缓冲液、RNase抑制剂、特异性引物和荧光探针。",
        "12. 根据权利要求1所述的微流控前处理芯片，其特征在于，所述第五区域的数字PCR芯片对接端口选自标准鲁尔接头、平口密封对接面或芯片内建微滴发生器。",
        "13. 根据权利要求1所述的微流控前处理芯片，其特征在于，所述芯片基体材料选自环烯烃共聚物、聚甲基丙烯酸甲酯或聚碳酸酯；所述芯片的整体外形尺寸为70-80 mm × 20-30 mm × 2-5 mm。",
        "14. 根据权利要求1所述的微流控前处理芯片，其特征在于，所述芯片还包含多个试剂预储池，分别预封装有裂解缓冲液、结合液、洗涤液、洗脱液以及数字PCR或反转录数字PCR反应母液，所述试剂预储池通过微通道和阀控结构与对应区域连通。",
        "15. 根据权利要求1或14所述的微流控前处理芯片，其特征在于，所述封闭流路包括穿刺密封膜、单向阀、隔膜阀、废液储腔和疏水排气膜中的至少一种。",
        "16. 一种利用权利要求1-15中任一项所述的微流控前处理芯片进行粪便样本中腹泻病原体数字PCR绝对定量检测的方法，其特征在于，包括：将粪便样本悬液注入第一区域；驱动悬液流经微柱阵列和多孔膜/捕获层富集结构；通过反向冲洗将富集的病原体带入第二区域；在第二区域中进行化学裂解、机械裂解和热辅助裂解；使裂解液流经第三区域以去除抑制剂并纯化核酸；在第四区域中将洗脱核酸与数字PCR或反转录数字PCR反应母液混合；通过第五区域将混合反应液导入数字PCR平台。",
        "17. 根据权利要求16所述的方法，其特征在于，步骤总耗时不超过30分钟，且除样本加入外，其余试剂释放和流体驱动由外部控制单元按预设时序完成。",
        "18. 根据权利要求16或17所述的方法，其特征在于，所述方法适用于检测粪便样本中的RNA病毒、DNA病毒和细菌，所述RNA病毒包括轮状病毒、诺如病毒、星状病毒和札如病毒中的至少一种，所述DNA病毒包括腺病毒40/41型，所述细菌包括沙门氏菌、志贺氏菌、弯曲菌、艰难梭菌、霍乱弧菌、副溶血弧菌和致泻性大肠杆菌中的至少一种。",
        "19. 一种腹泻病原体数字PCR检测系统，其特征在于，包括权利要求1-15中任一项所述的微流控前处理芯片、外接控制单元以及数字PCR平台，所述外接控制单元包含气泵或注射泵、温度控制器和频率发生器。",
    ]
    for claim in claims:
        add_p(doc, claim, first_line=False)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run("三、说明书附图")
    set_font(r, size=16, bold=True)
    for text in [
        "图1：微流控前处理芯片总体结构示意图（对应文件：patent_fig1_overall_修订版.svg）。",
        "图2：第一区域与第二区域结构示意图（对应文件：patent_fig2_zone12_修订版.svg）。",
        "图3：第三区域、第四区域及第五区域结构示意图（对应文件：patent_fig3_zone345_修订版.svg）。",
        "图4：传统方法与本发明方法流程对比图（对应文件：patent_fig4_comparison_修订版.svg）。",
    ]:
        add_p(doc, text)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run("四、说明书摘要")
    set_font(r, size=16, bold=True)
    add_p(doc, "本发明公开了一种用于粪便样本中腹泻病原体核酸检测的集成化微流控前处理芯片及其与数字PCR的联用方法。该芯片包括依次连通的样本前过滤与病原体富集区、裂解区、抑制剂去除与核酸纯化区、核酸洗脱与数字PCR或反转录数字PCR反应液混合区以及数字PCR芯片对接端口。样本前过滤与病原体富集区通过微柱阵列和多孔膜/捕获层结构处理复杂粪便基质；裂解区通过化学裂解剂、裂解微珠、压电陶瓷振荡器和加热模块释放核酸；抑制剂去除与核酸纯化区通过壳聚糖修饰通道和二氧化硅基固相萃取膜协同去除胆盐、多酚、腐殖酸、多糖和血红素等PCR抑制剂；混合区可根据靶标类型配置数字PCR或反转录数字PCR反应体系。本发明能够在封闭流路中完成粪便样本前处理、核酸纯化和数字PCR反应液配制，减少人工开盖转移，降低交叉污染风险，并适用于腹泻相关RNA病毒、DNA病毒和细菌的快速绝对定量检测。")

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run("五、摘要附图")
    set_font(r, size=16, bold=True)
    add_p(doc, "摘要附图建议采用图1。")

    doc.save(DOCX_OUT)


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    build_svgs()
    build_docx()
    print(DOCX_OUT)


if __name__ == "__main__":
    main()
