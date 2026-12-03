<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
        <button v-if="showCrossFeatures" class="btn accent" data-testid="cross-chain" type="button" @click="loadCrossSummary">
          跨模块链路
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <!-- 钻孔进度看板 (borehole_record 专属) -->
    <div v-if="meta.key === 'borehole_record'" class="dashboard-section">
      <h3>钻孔进度看板</h3>
      <div class="progress-board">
        <div v-for="(bh, idx) in boreholeProgress" :key="idx" class="progress-bar-row">
          <span class="bh-label">{{ bh.id }}</span>
          <div class="progress-track">
            <div class="progress-fill" :style="{ width: bh.pct + '%', backgroundColor: bh.color }"></div>
          </div>
          <span class="bh-status">{{ bh.status }}</span>
          <span class="bh-depth">{{ bh.depth }}m</span>
        </div>
      </div>
    </div>

    <!-- 地层可视化 (stratum_layer 专属) -->
    <div v-if="meta.key === 'stratum_layer'" class="dashboard-section">
      <h3>地层柱状可视化</h3>
      <div class="stratum-viz">
        <div v-for="(layer, idx) in stratumVisualData" :key="idx" class="stratum-bar"
             :style="{ height: layer.height + 'px', backgroundColor: layer.color }">
          <span class="stratum-name">{{ layer.name }}</span>
          <span class="stratum-depth">{{ layer.depth }}m</span>
        </div>
      </div>
    </div>

    <!-- 试验数据联动 (lab_test 专属) -->
    <div v-if="meta.key === 'lab_test'" class="dashboard-section">
      <h3>试验数据联动</h3>
      <div class="test-linkage">
        <div v-for="(test, idx) in testLinkageData" :key="idx" class="linkage-card">
          <div class="linkage-header">
            <strong>{{ test.id }}</strong>
            <span :class="'badge ' + test.statusClass">{{ test.status }}</span>
          </div>
          <div class="linkage-body">
            <span>样品: {{ test.sampleId }}</span>
            <span>项目: {{ test.project }}</span>
            <span v-if="test.result">结果: {{ test.result }}</span>
          </div>
        </div>
      </div>
    </div>

    <!-- 跨模块链路摘要面板 -->
    <div v-if="crossSummary" class="dashboard-section cross-chain-panel">
      <h3>跨模块链路摘要</h3>
      <div class="chain-stats">
        <span class="chain-item">链路深度: {{ crossSummary.chain_depth }}</span>
        <span class="chain-item" :class="{ broken: !crossSummary.chain_valid }">
          {{ crossSummary.chain_valid ? '链路完整' : '链路断裂: ' + crossSummary.broken_at }}
        </span>
        <span class="chain-item">子记录: {{ crossSummary.children_count }}</span>
      </div>
      <div v-if="crossSummary.children_summary" class="children-list">
        <span v-for="(cnt, module) in crossSummary.children_summary" :key="module" class="child-tag">
          {{ module }}: {{ cnt }}
        </span>
      </div>
    </div>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)"
            @click="rowClick(row)" class="clickable-row">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>
            <span :class="statusBadge(String(row.status))">{{ row.status }}</span>
            <span v-if="row.abnormal" class="abnormal-dot" title="异常标记">!</span>
          </td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click.stop="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <!-- 记录详情/联动弹窗 -->
    <div v-if="selectedRow" class="modal-backdrop" data-testid="detail-modal">
      <div class="modal wide-modal">
        <h3>{{ meta.entity }}详情 — {{ selectedRow[meta.fields[0]] }}</h3>
        <div class="detail-grid">
          <div v-for="field in meta.fields" :key="field" class="detail-field">
            <label>{{ field }}</label>
            <span>{{ selectedRow[field] || '—' }}</span>
          </div>
        </div>
        <div v-if="rowCrossChain" class="detail-chain">
          <h4>数据链路追溯</h4>
          <div class="chain-path">
            <span v-for="(node, idx) in rowCrossChain.chain" :key="idx" class="chain-node">
              {{ node.module }}
              <span v-if="idx < rowCrossChain.chain.length - 1" class="chain-arrow">&rarr;</span>
            </span>
          </div>
        </div>
        <button class="btn" type="button" @click="selectedRow = null; rowCrossChain = null">关闭</button>
      </div>
    </div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="correctionRow" class="modal-backdrop" data-testid="correction-modal">
      <form class="modal" @submit.prevent="submitCorrection">
        <h3>登记原位测试更正 — {{ correctionRow[meta.fields[0]] }}</h3>
        <p class="page-desc">
          更正登记后原报告交付范围不变；复核通过前，新建接件不得使用待更正材料。
        </p>
        <label class="create-field">
          <span>更正后结果</span>
          <input v-model="correctionValue" data-testid="correction-value" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="correctionRow = null">取消</button>
          <button class="btn primary" data-testid="submit-correction" type="submit">确认登记</button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { toRef } from 'vue'
import { useWorkbench } from '@/composables/useWorkbench'

const props = defineProps<{ moduleKey: string }>()
const moduleKeyRef = toRef(props, 'moduleKey')

const {
  meta, rows, total, errorMessage, filters, filterFields,
  showCreate, creating, createValues, showCrossFeatures,
  crossSummary, selectedRow, rowCrossChain,
  stats, statusSummary, boreholeProgress, stratumVisualData,
  testLinkageData, statusBadge,
  resetFilters, exportRows, openCreate, submitCreate,
  runAction, loadCrossSummary, rowClick, reload,
  correctionRow, correctionValue, submitCorrection,
} = useWorkbench(moduleKeyRef)
</script>

<style scoped>
.dashboard-section {
  margin: 12px 0;
  padding: 12px 16px;
  background: var(--card-bg, #f8fafc);
  border: 1px solid var(--border-color, #e2e8f0);
  border-radius: 8px;
}
.progress-board { display: flex; flex-direction: column; gap: 8px; }
.progress-bar-row { display: flex; align-items: center; gap: 10px; }
.bh-label { min-width: 90px; font-weight: 600; font-size: 13px; }
.progress-track { flex: 1; height: 10px; background: #e5e7eb; border-radius: 5px; overflow: hidden; }
.progress-fill { height: 100%; border-radius: 5px; transition: width 0.4s; }
.bh-status { min-width: 70px; font-size: 12px; color: #6b7280; }
.bh-depth { min-width: 50px; font-size: 12px; color: #374151; text-align: right; }

.stratum-viz { display: flex; flex-direction: column-reverse; border-left: 2px solid #374151; border-bottom: 2px solid #374151; min-height: 200px; padding: 0 8px; }
.stratum-bar { display: flex; flex-direction: column; justify-content: center; align-items: center; border: 1px solid rgba(0,0,0,0.15); border-radius: 3px 3px 0 0; min-width: 120px; transition: all 0.2s; }
.stratum-bar:hover { opacity: 0.85; transform: scaleX(1.05); }
.stratum-name { font-size: 12px; font-weight: 600; color: #1f2937; }
.stratum-depth { font-size: 11px; color: #4b5563; }

.test-linkage { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 8px; }
.linkage-card { padding: 10px; background: #fff; border: 1px solid #e5e7eb; border-radius: 6px; }
.linkage-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; }
.linkage-body { display: flex; flex-direction: column; gap: 3px; font-size: 12px; color: #6b7280; }
.badge { padding: 1px 8px; border-radius: 10px; font-size: 11px; font-weight: 600; }
.badge.done { background: #dcfce7; color: #166534; }
.badge.in-progress { background: #dbeafe; color: #1e40af; }
.badge.pending { background: #fef3c7; color: #92400e; }

.cross-chain-panel { background: #f0fdf4; border-color: #bbf7d0; }
.chain-stats { display: flex; gap: 16px; flex-wrap: wrap; }
.chain-item { font-size: 13px; color: #374151; }
.chain-item.broken { color: #dc2626; font-weight: 600; }
.children-list { margin-top: 8px; display: flex; gap: 6px; flex-wrap: wrap; }
.child-tag { padding: 2px 8px; background: #dbeafe; border-radius: 10px; font-size: 11px; color: #1e40af; }

.wide-modal { max-width: 640px; }
.detail-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin: 12px 0; }
.detail-field { display: flex; flex-direction: column; }
.detail-field label { font-size: 11px; color: #9ca3af; }
.detail-field span { font-size: 14px; color: #1f2937; }
.detail-chain { margin: 12px 0; padding: 10px; background: #f0fdf4; border-radius: 6px; }
.chain-path { display: flex; align-items: center; flex-wrap: wrap; gap: 4px; }
.chain-node { font-size: 12px; padding: 2px 6px; background: #dbeafe; border-radius: 4px; color: #1e40af; }
.chain-arrow { color: #9ca3af; margin: 0 2px; }

.clickable-row { cursor: pointer; }
.clickable-row:hover { background: #f0fdf4; }

.abnormal-dot { display: inline-block; width: 8px; height: 8px; background: #ef4444; border-radius: 50%; margin-left: 6px; vertical-align: middle; }

.badge-pending { color: #92400e; font-weight: 600; }
.badge-active { color: #1e40af; font-weight: 600; }
.badge-progress { color: #047857; font-weight: 600; }
.badge-done { color: #6b7280; }
</style>