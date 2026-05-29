---
description: 单篇科研论文分析 pipeline，适用于单细胞/多组学方法论文与数据集论文
---

# Paper Pipeline

对论文 `$ARGUMENTS` 运行一个长期可复用的科研分析流程。

## 目标

将论文拆成两个正交视角：
1. **方法视角**：模型怎么做
2. **数据视角**：数据是什么、适合做什么

## 推荐执行顺序

### Step 1. 论文入库 / Markdown 化
如果输入是 PDF：
- 优先使用 `/pdf-to-md-mineru` 转成 Markdown
- 若已存在对应 `.md`，优先复用而不是重复转换

### Step 2. 判断论文类型
快速判断该论文更偏向：
- 方法论文（method-heavy）
- 数据集论文（dataset-heavy）
- 混合型论文（method + dataset）

### Step 3. 选择分析路径

#### A. 方法论文
依次调用：
- `scpaper-analyst`
- `reverse-engineer`
- `code-mapper`
- `model-critic`

#### B. 数据集论文
依次调用：
- `dataset-analyst`
- `dataset-profiler`

#### C. 混合型论文
同时覆盖：
- 方法链：`scpaper-analyst` + `reverse-engineer`
- 数据链：`dataset-analyst` + `dataset-profiler`
- 如需实现映射，再补 `code-mapper`

## 输出模板

```markdown
# Paper Pipeline Report

## Paper Type
- method / dataset / hybrid

## Method View
- Contributions
- Pipeline
- Innovations
- Limitations

## Dataset View
- Scale
- Modalities
- Annotation
- Batch Effects
- Data Structure
- Use Cases

## Modeling Takeaways
- Main strengths
- Main bottlenecks
- Reproduction risk

## Suggested Next Step
- Read next section
- Compare with another paper
- Start reverse engineering
- Build implementation plan
```

## 使用建议

- 如果你要“按章节带读”，优先沿文章章节推进，但每章都同时抽取方法信息和数据信息。
- 如果你要“快速决定值不值得复现”，重点看 `reverse-engineer + model-critic + dataset-profiler`。
- 如果你要“为 scMoET 找数据”，重点看 `dataset-analyst + dataset-profiler`。
