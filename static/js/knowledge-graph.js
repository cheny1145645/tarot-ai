/**
 * knowledge-graph.js
 * 知识图谱面板功能模块（含 vis.js 可视化）
 * 依赖：全局 KB_API 变量在 index.html 中定义
 */

// ==================== 知识图谱功能 ====================

let _vizNetwork = null;

function clearGraphViz() {
    const empty = document.getElementById('graphVizEmpty');
    const canvas = document.getElementById('graphVizCanvas');
    if (_vizNetwork) { _vizNetwork.destroy(); _vizNetwork = null; }
    canvas.innerHTML = '';
    if (empty) empty.style.display = '';
}

async function loadGraphStats() {
    try {
        const [statsResp, confResp] = await Promise.all([
            fetch(`${KB_API}/graph/builtin/stats`),
            fetch(`${KB_API}/graph/builtin/confidence?top=8&bottom=8`),
        ]);

        if (statsResp.ok) {
            const stats = await statsResp.json();
            document.getElementById('gstatNodesNum').textContent = stats.total_nodes ?? '—';
            document.getElementById('gstatEdgesNum').textContent = stats.total_edges ?? '—';
            document.getElementById('gstatConfNum').textContent = stats.avg_confidence != null
                ? stats.avg_confidence.toFixed(2) : '—';
        }

        if (confResp.ok) {
            const conf = await confResp.json();
            renderConfList('confHighList', conf.highest || [], true);
            renderConfList('confLowList', conf.lowest  || [], false);
        }
    } catch (e) {
        document.getElementById('gstatNodesNum').textContent = '—';
        document.getElementById('gstatEdgesNum').textContent = '—';
        document.getElementById('gstatConfNum').textContent = '—';
    }
}

function renderConfList(elId, items, isHigh) {
    const el = document.getElementById(elId);
    if (!items.length) {
        el.innerHTML = '<div class="conf-list-empty">暂无数据</div>';
        return;
    }
    el.innerHTML = items.map(item => {
        const conf = item.confidence ?? 3;
        const pct = Math.round(conf / 5 * 100);
        let badgeClass = conf >= 4 ? 'graph-conf-high' : conf >= 2.5 ? 'graph-conf-mid' : 'graph-conf-low';
        let barColor = conf >= 4 ? '#22c55e' : conf >= 2.5 ? 'var(--primary)' : '#ef4444';
        return `<div class="conf-item">
            <span class="conf-item-name">${item.name}</span>
            <div class="conf-bar-wrap">
                <div class="conf-bar" style="width:${pct}%;background:${barColor};"></div>
                <span class="conf-val ${badgeClass}" style="background:none;">${conf.toFixed(1)}</span>
            </div>
        </div>`;
    }).join('');
}

async function queryCardGraph() {
    const input = document.getElementById('graphQueryInput').value.trim();
    if (!input) return;
    const resultEl = document.getElementById('graphQueryResult');
    resultEl.innerHTML = '<div style="color:var(--text-muted);font-size:0.84rem;">查询中...</div>';

    try {
        const resp = await fetch(`${KB_API}/graph/builtin/card/${encodeURIComponent(input)}?top_k=8`);
        if (!resp.ok) {
            const err = await resp.json();
            throw new Error(err.detail || '查询失败');
        }
        const data = await resp.json();
        const node = data.node || {};
        const neighbors = data.neighbors || [];
        const conf = node.confidence ?? 3;
        const badgeClass = conf >= 4 ? 'graph-conf-high' : conf >= 2.5 ? 'graph-conf-mid' : 'graph-conf-low';

        let html = `
            <div style="margin-bottom:14px;display:flex;align-items:center;gap:12px;">
                <span style="font-size:1rem;color:var(--text-main);font-weight:600;">${data.card}</span>
                <span class="graph-conf-badge ${badgeClass}">置信度 ${conf.toFixed(2)}</span>
                <span style="font-size:0.8rem;color:var(--text-muted);">
                    ${node.element || ''}元素 · ${node.is_major ? '大阿尔卡纳' : node.suit || '小阿尔卡纳'}
                    ${node.planet ? '· ' + node.planet : ''}
                </span>
            </div>`;

        if (node.themes && node.themes.length) {
            html += `<div style="margin-bottom:12px;font-size:0.8rem;color:var(--text-muted);">
                主题原型：${node.themes.map(t => `<span class="graph-rel-tag">${t}</span>`).join(' ')}
            </div>`;
        }

        if (data.graph_context) {
            html += `<div style="font-size:0.82rem;color:var(--text-muted);margin-bottom:14px;padding:10px 14px;background:rgba(255,255,255,0.03);border-radius:8px;line-height:1.7;">${data.graph_context}</div>`;
        }

        if (neighbors.length) {
            html += `<div class="conf-ranking-title" style="margin-bottom:8px;">关联牌（图谱邻居）</div>`;
            html += neighbors.map(n => {
                const nc = n.confidence ?? 3;
                const nc_class = nc >= 4 ? 'graph-conf-high' : nc >= 2.5 ? 'graph-conf-mid' : 'graph-conf-low';
                return `<div class="graph-rel-item">
                    <span>${n.to}</span>
                    <div style="display:flex;gap:6px;align-items:center;">
                        <span class="graph-rel-tag">${n.relation}</span>
                        <span class="graph-conf-badge ${nc_class}">${nc.toFixed(1)}</span>
                        <span style="color:var(--text-muted);font-size:0.75rem;">权重 ${n.weight}</span>
                    </div>
                </div>`;
            }).join('');
        } else {
            html += '<div style="color:var(--text-muted);font-size:0.84rem;">暂无图谱关联数据</div>';
        }

        resultEl.innerHTML = html;

        // 渲染 vis.js 可视化
        renderGraphViz(data.card, neighbors, node);

    } catch(e) {
        resultEl.innerHTML = `<div style="color:var(--accent-rose);font-size:0.84rem;">查询失败：${e.message}</div>`;
    }
}

function renderGraphViz(centerCard, neighbors, centerNode) {
    if (typeof vis === 'undefined') return;  // vis.js 未加载则跳过

    const empty = document.getElementById('graphVizEmpty');
    const canvas = document.getElementById('graphVizCanvas');
    if (empty) empty.style.display = 'none';

    if (_vizNetwork) { _vizNetwork.destroy(); _vizNetwork = null; }

    // 关系类型 → 颜色
    const REL_COLORS = {
        '愚人旅程':  '#a0a0b0',
        '元素同类':  '#6366f1',
        '元素对冲':  '#ef4444',
        '主题关联':  '#22c55e',
        '数字序列':  '#f59e0b',
    };

    const conf = centerNode.confidence ?? 3;
    const centerColor = conf >= 4 ? '#22c55e' : conf >= 2.5 ? '#c9a227' : '#ef4444';

    const nodes = [{ id: centerCard, label: centerCard, color: { background: centerColor, border: '#fff' }, font: { color: '#fff', size: 14 }, size: 22 }];
    const edges = [];

    neighbors.forEach((n, i) => {
        const nc = n.confidence ?? 3;
        const nodeColor = nc >= 4 ? '#22c55e' : nc >= 2.5 ? '#818cf8' : '#f87171';
        nodes.push({ id: n.to, label: n.to, color: { background: nodeColor, border: '#555' }, font: { color: '#e8e6e3', size: 12 }, size: 16 });
        edges.push({
            from: centerCard,
            to: n.to,
            label: n.relation,
            color: { color: REL_COLORS[n.relation] || '#555', opacity: 0.8 },
            font: { color: '#aaa', size: 10, align: 'middle' },
            width: Math.max(1, n.weight * 2),
        });
    });

    const data = {
        nodes: new vis.DataSet(nodes),
        edges: new vis.DataSet(edges),
    };

    const options = {
        layout: { improvedLayout: true },
        physics: {
            enabled: true,
            stabilization: { iterations: 100 },
            barnesHut: { gravitationalConstant: -3000, springLength: 120 },
        },
        interaction: { hover: true, tooltipDelay: 200 },
        nodes: {
            shape: 'dot',
            borderWidth: 2,
            shadow: { enabled: true, color: 'rgba(0,0,0,0.5)', size: 8 },
        },
        edges: {
            smooth: { type: 'curvedCW', roundness: 0.2 },
            arrows: { to: { enabled: true, scaleFactor: 0.6 } },
        },
    };

    _vizNetwork = new vis.Network(canvas, data, options);

    // 双击节点展开邻居
    _vizNetwork.on('doubleClick', async function(params) {
        if (params.nodes.length === 0) return;
        const clickedNode = params.nodes[0];
        document.getElementById('graphQueryInput').value = clickedNode;
        queryCardGraph();
    });
}
