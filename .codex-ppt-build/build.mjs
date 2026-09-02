import fs from "node:fs/promises";
import { Presentation, PresentationFile } from "@oai/artifact-tool";
import { buildSlide19 } from "./slide-19.mjs";
import { buildSlide13 } from "./slide-13.mjs";
import { buildSlide10 } from "./slide-10.mjs";

const OUT = "F:/Pythonproject/PerfSage/PerfSage_领导汇报_初版.pptx";
const PREVIEW = "F:/Pythonproject/PerfSage/.codex-ppt-build/rendered";

function para(run, size = 24, bold = false, color = "#000000") {
  return {
    runs: [{ run, textStyle: { fontSize: `${size}px`, typeface: "Microsoft YaHei", color, bold } }],
    paragraphStyle: { lineSpacingPercent: 112000 },
    spaceAfter: 450,
  };
}

function title(run) { return para(run, 39, true); }
function block(head, body) {
  return {
    titleGoesHere: para(head, 27, true, "#1769AA"),
    loremIpsumDolorSitAmetConsecteturAdipiscing: para(body, 20, false, "#222222"),
  };
}

async function writeBlob(path, blob) {
  await fs.writeFile(path, new Uint8Array(await blob.arrayBuffer()));
}

async function main() {
  await fs.mkdir(PREVIEW, { recursive: true });
  const presentation = Presentation.create({ slideSize: { width: 1280, height: 720 } });

  buildSlide19(presentation, {
    footer1: "01",
    title: title("PerfSage：把性能定位结果转成可落地的优化方案"),
    body1: {
      topic: para("当前断点", 22, true, "#1769AA"),
      loremIpsumDolorSitAmetConsecteturAdipiscing: para(
        "现有系统已经能发现问题、沉淀性能事实，但从“发现异常”到“形成可信方案”，仍高度依赖资深工程师串联证据、理解代码并设计验证。PerfSage补齐的是这一段方案生产能力。",
        22
      ),
    },
    stat1: para("更快", 44, true, "#1769AA"),
    stat2: para("更稳", 44, true, "#1769AA"),
    stat3: para("可复用", 44, true, "#1769AA"),
    body2: para("缩短从问题发现到方案初稿的时间，把专家精力留给关键判断。", 20),
    body3: para("每条重要结论绑定证据；证据不足就明确补证，不让模型“猜答案”。", 20),
    body4: para("将优秀工程师的分析路径沉淀为规则、模式卡和统一验收口径。", 20),
  });

  buildSlide13(presentation, {
    footer1: "02",
    title: title("核心思路：程序守住事实边界，模型负责方案推理"),
    body1: block("1｜标准化输入", "把Codrax结论、性能事实、关键路径、代码锚点和真机约束封装为单一IssueCard。"),
    body2: block("2｜先校验证据", "确定性检查关键字段和因果链；缺证据直接返回补证清单，避免无效模型调用。"),
    body3: block("3｜按需理解代码", "只围绕少量代码锚点查询源码、调用关系、配置和历史案例，不把整个大仓喂给模型。"),
    body4: block("4｜输出可评审方案", "生成最多3个候选方向，并给出机制、影响范围、风险、待确认项、验证计划和证据引用。"),
  });

  buildSlide10(presentation, {
    footer1: "03",
    title: title("建议用历史案例盲测起步，先证明质量再扩大范围"),
    body1: para("低风险落地路径", 30, true, "#1769AA"),
    body2: {
      loremIpsumDolorSitAmetConsecteturAdipiscing: para("阶段一｜离线验证\n选取15～20个已解决案例盲测，对比生成方案与真实修复结论。", 22),
      loremIpsumDolorSitAmetConsecteturAdipiscing2: para("阶段二｜小范围试点\n接入代码搜索与调用图，覆盖启动、主线程、Binder、锁/线程池、缓存与I/O。", 22),
    },
    label1: para("根因方向正确率 ≥ 80%", 24, true),
    label2: para("有效方向 Top-3 召回 ≥ 70%", 24, true),
    label3: para("证据引用正确率 ≥ 90%", 24, true),
    label4: para("泛泛方案 < 20%", 24, true),
    label5: para("明显危险建议 < 5%", 24, true),
  });

  for (const [i, slide] of presentation.slides.items.entries()) {
    await writeBlob(`${PREVIEW}/slide-${i + 1}.png`, await presentation.export({ slide, format: "png", scale: 1.5 }));
    await fs.writeFile(`${PREVIEW}/slide-${i + 1}.layout.json`, await (await slide.export({ format: "layout" })).text());
  }
  await writeBlob(`${PREVIEW}/montage.webp`, await presentation.export({ format: "webp", montage: true, scale: 1 }));
  const pptx = await PresentationFile.exportPptx(presentation);
  await pptx.save(OUT);
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
