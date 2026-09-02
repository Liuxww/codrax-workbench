import fs from "node:fs/promises";
import { Presentation, PresentationFile } from "@oai/artifact-tool";
import { buildSlide19 } from "./slide-19.mjs";
import { buildSlide13 } from "./slide-13.mjs";
import { buildSlide10 } from "./slide-10.mjs";

const OUT = "F:/Pythonproject/PerfSage/PerfSage_Workshop_最终版愿景.pptx";
const PREVIEW = "F:/Pythonproject/PerfSage/.codex-ppt-build/workshop-rendered";

function para(run, size = 24, bold = false, color = "#000000") {
  return {
    runs: [{ run, textStyle: { fontSize: `${size}px`, typeface: "Microsoft YaHei", color, bold } }],
    paragraphStyle: { lineSpacingPercent: 112000 },
    spaceAfter: 450,
  };
}

const title = (run) => para(run, 39, true);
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
    title: title("性能优化不应止于发现异常，而要回答最值得解决什么"),
    body1: {
      topic: para("新的决策起点", 22, true, "#1769AA"),
      loremIpsumDolorSitAmetConsecteturAdipiscing: para(
        "最终能力要把研发侧的性能事实，与现网用户规模、体验分布和差评反馈连接起来，让优化优先级从“技术指标异常”升级为“用户价值判断”。",
        23
      ),
    },
    stat1: para("多少人", 40, true, "#1769AA"),
    stat2: para("多痛", 40, true, "#1769AA"),
    stat3: para("先做谁", 40, true, "#1769AA"),
    body2: para("影响了哪些用户、机型、版本、区域和使用场景？", 20),
    body3: para("是否与启动慢、卡顿、耗电等差评和工单集中出现？", 20),
    body4: para("综合用户影响、技术根因与工程成本，确定最优先的课题。", 20),
  });

  buildSlide13(presentation, {
    footer1: "02",
    title: title("三类证据共同支撑从用户感知到工程方案的洞察"),
    body1: block("技术证据｜为什么发生", "Trace、关键路径、代码锚点、调用关系和运行配置，构建可追溯的性能因果链。"),
    body2: block("现网大数据｜影响有多大", "汇总性能打点、用户规模、机型与版本分布、趋势变化，识别真实影响面。"),
    body3: block("差评反馈｜用户如何感知", "聚合差评、工单和论坛反馈，将自然语言体验问题归因到可分析的场景标签。"),
    body4: block("方案洞察｜应该怎么做", "输出优先级、候选方案、影响人群、收益假设、风险边界及灰度验证计划。"),
  });

  buildSlide10(presentation, {
    footer1: "03",
    title: title("最终形成持续学习的性能优化决策闭环"),
    body1: para("每一次上线，都成为下一次决策的证据", 29, true, "#1769AA"),
    body2: {
      loremIpsumDolorSitAmetConsecteturAdipiscing: para("闭环不是一次生成建议，而是持续回答：问题是否真实、方案是否有效、用户是否感知到改善。", 23),
      loremIpsumDolorSitAmetConsecteturAdipiscing2: para("技术因果、统计相关和待验证假设必须明确区分；最终判断仍由工程师结合业务约束完成。", 23),
    },
    label1: para("1 发现｜现网打点 + 用户反馈", 23, true),
    label2: para("2 判断｜影响规模 + 用户价值", 23, true),
    label3: para("3 洞察｜技术根因 + 候选方案", 23, true),
    label4: para("4 验证｜灰度实验 + 体验变化", 23, true),
    label5: para("5 学习｜沉淀有效模式与失败边界", 23, true),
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
