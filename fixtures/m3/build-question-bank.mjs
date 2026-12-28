// 题库导入的合成 Excel 输入。此脚本只生成样例，不读取业务数据库。
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { FileBlob, SpreadsheetFile, Workbook } from "@oai/artifact-tool";

const dir = path.dirname(fileURLToPath(import.meta.url));
const target = path.resolve(process.argv[2] || path.join(dir, "question-bank-template.xlsx"));
const book = Workbook.create({ defaultFont: "Helvetica Neue" });
const questions = book.worksheets.add("题库");
const rows = [
  ["知识点", "题型", "题干", "选项A", "选项B", "选项C", "选项D", "答案", "解析", "提示"],
  ["进程调度", "单选题", "在单处理器系统中，调度器从哪种状态的进程中选择下一个运行者？",
    "阻塞", "就绪", "终止", "新建", "B", "就绪进程已具备运行条件，正在等待处理器。", "先区分等待处理器和等待外部事件。"],
  ["进程调度", "简答题", "先来先服务调度算法的英文缩写是什么？请用大写字母作答。",
    null, null, null, null, "FCFS", "First Come, First Served 的首字母组成 FCFS。", "回忆这条规则的完整英文名称。"],
  ["进程调度", "开放题", "轮转调度的时间片过短时，系统可能付出什么代价？",
    null, null, null, null, "上下文切换可能占用更多处理器时间。",
    "切换需要保存和恢复执行现场。应结合任务长度、响应要求与切换成本讨论。",
    "比较同一任务在不同时间片长度下需要切换的次数。"],
];

const grid = questions.getRange("A1:J4");
grid.values = rows;
grid.format.font = { name: "Helvetica Neue", size: 10, color: "#162B39" };
grid.format.verticalAlignment = "center";
grid.format.wrapText = true;
grid.format.rowHeight = 54;
const widths = [14, 12, 31, 10, 10, 10, 10, 21, 33, 25];
widths.forEach((width, column) => {
  questions.getRangeByIndexes(0, column, 4, 1).format.columnWidth = width;
});
const table = questions.tables.add("A1:J4", true, "QuestionBank");
table.style = "TableStyleLight1";
table.showFilterButton = true;
const header = questions.getRange("A1:J1");
header.format.fill = "#E3F1EF";
header.format.font = { name: "Helvetica Neue", size: 10, color: "#124940", bold: true };
header.format.rowHeight = 27;
header.format.horizontalAlignment = "center";
questions.getRange("D2:G4").format.horizontalAlignment = "center";
questions.getRange("B2:B1001").dataValidation = {
  rule: { type: "list", values: ["单选题", "简答题", "开放题"] },
};
questions.freezePanes.freezeRows(1);
book.recalculate();
await fs.mkdir(path.dirname(target), { recursive: true });
await (await SpreadsheetFile.exportXlsx(book)).save(target);

const reopened = await SpreadsheetFile.importXlsx(await FileBlob.load(target));
const imported = reopened.worksheets.getItem("题库");
assert.deepEqual(imported.getRange("A1:J4").values, rows);
const errors = await reopened.inspect({
  kind: "match",
  searchTerm: "#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!|#SPILL!|#CALC!",
  options: { useRegex: true, maxResults: 5 },
});
console.log((await reopened.inspect({
  kind: "table", range: "题库!A1:J4", include: "values,formulas", tableMaxRows: 4, tableMaxCols: 10,
})).ndjson);
console.log(errors.ndjson);
if (process.argv[3]) {
  const preview = await reopened.render({ sheetName: "题库", range: "A1:J4", scale: 1.25, format: "png" });
  await fs.writeFile(path.resolve(process.argv[3]), new Uint8Array(await preview.arrayBuffer()));
}
