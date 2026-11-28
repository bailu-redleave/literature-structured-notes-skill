# 同领域多篇论文并排对比矩阵模板（Multi-Paper Comparison Matrix）

> 使用方式：对每篇论文运行 `render_notes.py` 生成 `paper_card.json` 与 `comparison_row.csv`，再将多篇结果汇总至下表进行横向对比，所有结论与数值均须保留篇内页码/图表锚点。

## 1. 核心字段横向对比表

| 论文标识 (`case_id`) | 标题与年份 | 研究问题 | 数据/材料与规模 | 核心方法 | 关键实验/方法条件 | 结论成立前提 (`validity_preconditions`) | 量化主发现（含锚点） | 主要局限 (`limitations`) | 核验状态 |
|-|-|-|-|-|-|-|-|-|-|
| `paper-A` | `<Title A (Year)>` | `<RQ A>` | `<Data A>` | `<Method A>` | `<Cond A>` | `<Precond A>` | `<Metric A [p.X \| Table 1]>` | `<Limit A>` | `completed` |
| `paper-B` | `<Title B (Year)>` | `<RQ B>` | `<Data B>` | `<Method B>` | `<Cond B>` | `<Precond B>` | `<Metric B [p.Y \| Fig. 2]>` | `<Limit B>` | `completed` |

---

## 2. 跨篇共识、分歧与不可直接比较项

### 跨篇共识
- <在相同/相近前提条件下得到一致支持的结论及各方锚点>

### 跨篇分歧与条件差异（严禁忽略前提条件直接比数值）
- **对比指标**：`<指标名>`
  - `paper-A`：`<数值 A>`，成立前提：`<条件 A>` `[p.X | Table 1]`
  - `paper-B`：`<数值 B>`，成立前提：`<条件 B>` `[p.Y | Table 2]`
  - **可比性判定**：`directly_comparable` / `condition_mismatch_not_directly_comparable` / `human_confirm_required`

### 缺失字段汇总（`not_reported`）
- 列出在部分论文中缺失、导致横向对比出现空缺的关键字段，避免用猜测填补空白。
