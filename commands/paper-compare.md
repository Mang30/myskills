---
description: 多篇科研论文/数据集论文对比 pipeline，适用于单细胞与多组学场景
---

# Paper Compare Pipeline

对多篇论文 `$ARGUMENTS` 执行结构化对比，优先面向单细胞与多组学研究。

## 工作流程

### 1. 逐篇预分析
对每篇论文先判断类型：
- method-heavy
- dataset-heavy
- hybrid

### 2. 分流分析
- 方法论文：使用 `scpaper-analyst`
- 数据集论文：使用 `dataset-analyst`
- 混合型论文：两者都用

### 3. 聚合对比
根据论文类型选择：
- 方法对比：`comparator`
- 数据对比：`dataset-comparator`
- 混合对比：先分别输出 method comparison 和 dataset comparison，再给综合建议

## 最低对比维度

### 方法维度
- Architecture
- Data representation
- Training strategy
- Scalability
- Reproducibility

### 数据维度
- Scale
- Modalities
- Annotation quality
- Batch diversity
- Pretraining suitability
- Cross-modality alignment

## 输出模板

```markdown
# Cross-paper Comparison Report

## Papers
- ...

## Method Comparison
- table
- key differences

## Dataset Comparison
- table
- key differences

## Final Recommendations
- Best for pretraining
- Best for integration
- Best for generation
- Best for reproduction
- Main caveats
```

## 特别适用场景

- 对比 scGPT / scVI / totalVI / 新多模态论文
- 对比多个 scHi-C / scHiCAR 数据集论文
- 为 foundation model 预训练筛语料
- 为跨模态生成任务筛 paired/unpaired 数据源
