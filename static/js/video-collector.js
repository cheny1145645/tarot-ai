/**
 * video-collector.js
 * 视频采集面板功能模块
 * 依赖：全局 showToast(), refreshPendingRecords() 在 index.html 中定义
 */

// ==================== 视频采集 ====================

let _videoPollingTimer = null;

function startVideoPolling() {
    stopVideoPolling();
    _videoPollingTimer = setInterval(async () => {
        // 检查是否有 running 状态的任务
        try {
            const res = await fetch('/api/video/tasks');
            const data = await res.json();
            const hasRunning = (data.tasks || []).some(t => t.status === 'running' || t.status === 'pending');
            const indicator = document.getElementById('videoPollingIndicator');
            if (indicator) indicator.style.display = hasRunning ? '' : 'none';
            if (hasRunning) {
                renderVideoTaskList(data.tasks);
            }
        } catch(e) { /* 静默失败 */ }
    }, 3000);
}

function stopVideoPolling() {
    if (_videoPollingTimer) {
        clearInterval(_videoPollingTimer);
        _videoPollingTimer = null;
    }
    const indicator = document.getElementById('videoPollingIndicator');
    if (indicator) indicator.style.display = 'none';
}

function switchVideoSubTab(tab) {
    document.getElementById('videoSubTabUrl').classList.toggle('active', tab === 'url');
    document.getElementById('videoSubTabLocal').classList.toggle('active', tab === 'local');
    document.getElementById('videoPanelUrl').style.display   = tab === 'url'   ? '' : 'none';
    document.getElementById('videoPanelLocal').style.display = tab === 'local' ? '' : 'none';
}

async function checkVideoDeps() {
    const box = document.getElementById('videoDepsStatus');
    box.style.display = '';
    box.style.background = 'rgba(99,102,241,0.08)';
    box.style.border = '1px solid rgba(99,102,241,0.25)';
    box.innerHTML = '正在检查依赖...';
    try {
        const res = await fetch('/api/video/check_deps');
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        const ud = data.url_deps || {};
        const ld = data.local_deps || {};
        const lines = [
            '<b>链接采集（需要全部）：</b>',
            `　yt-dlp（视频下载）：${ud.yt_dlp ? '✅ 已安装' : '❌ 未安装 — pip install yt-dlp'}`,
            `　FFmpeg（音频提取）：${ud.ffmpeg ? '✅ 已安装' : '❌ 未安装 — 需系统级安装 ffmpeg'}`,
            `　faster-whisper（语音转写）：${ud.faster_whisper ? '✅ 已安装' : '❌ 未安装 — pip install faster-whisper'}`,
            '',
            '<b>本地文件转写（只需后两项）：</b>',
            `　FFmpeg：${ld.ffmpeg ? '✅ 已安装' : '❌ 未安装'}`,
            `　faster-whisper：${ld.faster_whisper ? '✅ 已安装' : '❌ 未安装'}`,
        ];
        const anyOk = data.url_ready || data.local_ready;
        box.style.background = anyOk ? 'rgba(34,197,94,0.06)' : 'rgba(239,68,68,0.06)';
        box.style.border     = anyOk ? '1px solid rgba(34,197,94,0.2)' : '1px solid rgba(239,68,68,0.2)';
        box.innerHTML = lines.join('<br>');
    } catch(e) {
        box.style.background = 'rgba(239,68,68,0.06)';
        box.style.border = '1px solid rgba(239,68,68,0.2)';
        box.innerHTML = `⚠️ 检查失败：${e.message}<br><small>请确认后端服务（端口8000）已启动</small>`;
    }
}

async function submitVideoUrl() {
    const url = document.getElementById('videoUrlInput').value.trim();
    const autoExtract = document.getElementById('autoExtractCheck').checked;
    const msg = document.getElementById('videoSubmitMsg');
    if (!url) { msg.style.color = '#ef4444'; msg.textContent = '请输入视频链接'; return; }
    msg.style.color = 'var(--text-muted)';
    msg.textContent = '提交中...';
    try {
        const res = await fetch('/api/video/submit', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ url, auto_extract: autoExtract }),
        });
        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            msg.style.color = '#ef4444';
            msg.textContent = '提交失败：' + (err.detail || `HTTP ${res.status}`);
            return;
        }
        const data = await res.json();
        msg.style.color = '#22c55e';
        msg.textContent = '✅ 已提交！任务ID：' + data.task_id;
        document.getElementById('videoUrlInput').value = '';
        setTimeout(refreshVideoTasks, 800);
        startVideoPolling();
    } catch(e) {
        msg.style.color = '#ef4444';
        msg.textContent = '网络错误：后端服务可能未启动（' + e.message + '）';
    }
}

// 本地文件上传
function handleVideoFileDrop(event) {
    event.preventDefault();
    document.getElementById('videoUploadZone').classList.remove('dragover');
    const file = event.dataTransfer.files[0];
    if (file) uploadLocalVideoFile(file);
}

function handleVideoFileSelect(event) {
    const file = event.target.files[0];
    if (file) uploadLocalVideoFile(file);
    event.target.value = '';
}

async function uploadLocalVideoFile(file) {
    const autoExtract = document.getElementById('autoExtractLocalCheck').checked;
    const msg = document.getElementById('videoLocalMsg');
    const allowedExts = ['.mp4','.mov','.avi','.mkv','.flv','.webm','.mp3','.m4a','.aac','.wav'];
    const ext = file.name.slice(file.name.lastIndexOf('.')).toLowerCase();
    if (!allowedExts.includes(ext)) {
        msg.style.color = '#ef4444';
        msg.textContent = `不支持的格式 ${ext}，支持：${allowedExts.join(', ')}`;
        return;
    }
    msg.style.color = 'var(--text-muted)';
    msg.textContent = `正在上传 ${file.name}（${(file.size/1024/1024).toFixed(1)} MB）...`;
    const formData = new FormData();
    formData.append('file', file);
    try {
        const url = `/api/video/upload?auto_extract=${autoExtract}`;
        const res = await fetch(url, { method: 'POST', body: formData });
        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            msg.style.color = '#ef4444';
            msg.textContent = '上传失败：' + (err.detail || `HTTP ${res.status}`);
            return;
        }
        const data = await res.json();
        msg.style.color = '#22c55e';
        msg.textContent = `✅ 上传成功！任务ID：${data.task_id}，文件大小：${data.file_size_mb} MB`;
        setTimeout(refreshVideoTasks, 800);
        startVideoPolling();
    } catch(e) {
        msg.style.color = '#ef4444';
        msg.textContent = '网络错误：' + e.message;
    }
}

function renderVideoTaskList(tasks) {
    const container = document.getElementById('videoTasksList');
    if (!tasks || tasks.length === 0) {
        container.innerHTML = '<div class="import-empty">暂无任务<br><small>提交链接或上传文件后，任务会出现在这里</small></div>';
        return;
    }
    container.innerHTML = tasks.map(t => {
        const statusClass = { pending: 'status-pending', running: 'status-running', done: 'status-done', failed: 'status-failed' }[t.status] || 'status-pending';
        const statusLabel = { pending: '等待中', running: '进行中', done: '已完成', failed: '失败' }[t.status] || t.status;
        const isLocal = (t.url || '').startsWith('[本地文件]');
        const typeLabel = isLocal ? '📁' : '🔗';
        const extractBtn = t.status === 'done'
            ? `<button class="btn btn-secondary" style="padding:4px 10px;font-size:0.78rem;" onclick="triggerExtraction('${t.task_id}')">提取知识点</button>`
            : '';
        const errorHint = t.status === 'failed' && t.error
            ? `<br><span style="color:#ef4444;font-size:0.75rem;">错误：${t.error.slice(0,120)}</span>`
            : '';
        const preview = t.transcript_preview || '';
        return `
        <div class="video-task-card">
            <div class="video-task-left">
                <div class="video-task-url">${typeLabel} ${t.url}</div>
                <div class="video-task-progress">${t.progress || t.status}${errorHint}${preview ? '<br><span style="color:var(--text-muted);font-size:0.78rem;">' + preview + '</span>' : ''}</div>
            </div>
            <div class="video-task-actions">
                <span class="video-task-status ${statusClass}">${statusLabel}</span>
                ${extractBtn}
            </div>
        </div>`;
    }).join('');
}

async function refreshVideoTasks() {
    const container = document.getElementById('videoTasksList');
    try {
        const res = await fetch('/api/video/tasks');
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        renderVideoTaskList(data.tasks);
    } catch(e) {
        container.innerHTML = `<div class="import-empty" style="color:#ef4444;">加载失败：${e.message}<br><small>请确认后端服务（端口8000）已启动</small></div>`;
    }
}

async function triggerExtraction(taskId) {
    showToast('正在提取知识点，请稍候...');
    try {
        const res = await fetch('/api/video/extract/' + taskId, { method: 'POST' });
        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            showToast('提取失败：' + (err.detail || `HTTP ${res.status}`));
            return;
        }
        const data = await res.json();
        if (data.status === 'skipped') {
            showToast('视频内容与塔罗无关，已跳过');
        } else if (data.status === 'empty') {
            showToast('未提取到有效知识点');
        } else {
            showToast(`✅ 提取完成，${data.item_count} 条知识点待审核`);
            refreshPendingRecords();
        }
    } catch(e) {
        showToast('提取失败：' + e.message);
    }
}

async function refreshPendingRecords() {
    const container = document.getElementById('videoPendingList');
    const badge = document.getElementById('videoPendingBadge');
    try {
        const res = await fetch('/api/video/pending');
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        const pending = (data.records || []).filter(r => r.status === 'pending');

        if (pending.length > 0) {
            badge.style.display = '';
            badge.textContent = pending.length;
        } else {
            badge.style.display = 'none';
        }

        if (!data.records || data.records.length === 0) {
            container.innerHTML = '<div class="import-empty">暂无待审核内容<br><small>提取完成后，知识点会出现在这里等待审核</small></div>';
            return;
        }

        container.innerHTML = data.records.map(r => {
            const statusLabel = { pending: '待审核', approved: '已入库', rejected: '已拒绝' }[r.status] || r.status;
            const statusClass = { pending: 'status-running', approved: 'status-done', rejected: 'status-failed' }[r.status] || '';
            const actions = r.status === 'pending' ? `
                <button class="btn btn-primary" style="padding:5px 14px;font-size:0.82rem;" onclick="approveRecord('${r.id}')">全部入库</button>
                <button class="btn btn-secondary" style="padding:5px 14px;font-size:0.82rem;" onclick="viewPendingDetail('${r.id}')">选择入库</button>
                <button class="btn btn-secondary" style="padding:5px 14px;font-size:0.82rem;color:#ef4444;" onclick="rejectRecord('${r.id}')">拒绝</button>
            ` : '';
            return `
            <div class="pending-record-card">
                <div class="pending-record-header">
                    <div>
                        <div class="pending-record-url">${r.video_url}</div>
                        <div class="pending-record-count">${r.item_count} 条知识点 · ${r.created_at ? r.created_at.slice(0,16) : ''}</div>
                    </div>
                    <span class="video-task-status ${statusClass}">${statusLabel}</span>
                </div>
                <div class="pending-record-actions">${actions}</div>
            </div>`;
        }).join('');
    } catch(e) {
        container.innerHTML = `<div class="import-empty" style="color:#ef4444;">加载失败：${e.message}</div>`;
    }
}

async function approveRecord(pendingId, selectedIndices) {
    showToast('正在入库，请稍候...');
    try {
        const body = { selected_indices: selectedIndices || null };
        const res = await fetch('/api/video/approve/' + pendingId, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            showToast('入库失败：' + (err.detail || `HTTP ${res.status}`));
            return;
        }
        const data = await res.json();
        if (data.status === 'ingested') {
            showToast(`✅ 已入库 ${data.ingested} 条知识点`);
            refreshPendingRecords();
        } else {
            showToast('入库返回异常：' + JSON.stringify(data));
        }
    } catch(e) {
        showToast('入库失败：' + e.message);
    }
}

async function rejectRecord(pendingId) {
    try {
        const res = await fetch('/api/video/reject/' + pendingId, { method: 'POST' });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        showToast('已拒绝');
        refreshPendingRecords();
    } catch(e) {
        showToast('操作失败：' + e.message);
    }
}

async function viewPendingDetail(pendingId) {
    try {
        const res = await fetch('/api/video/pending/' + pendingId);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        const items = data.items || [];
        if (!items.length) { showToast('无知识点数据'); return; }

        const existing = document.getElementById('pendingDetailModal');
        if (existing) existing.remove();

        const checkboxes = items.map((item, i) => {
            const cardLabel = item.card ? `<span class="pending-item-card">【${item.card}】</span>` : '';
            return `<label style="display:flex;gap:8px;align-items:flex-start;cursor:pointer;padding:6px 0;border-bottom:1px solid var(--border);">
                <input type="checkbox" checked data-idx="${i}" style="margin-top:3px;accent-color:var(--primary);">
                <div>${cardLabel}<span class="pending-item-topic">${item.topic}：</span>${item.content}</div>
            </label>`;
        }).join('');

        const modal = document.createElement('div');
        modal.id = 'pendingDetailModal';
        modal.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,0.7);z-index:9999;display:flex;align-items:center;justify-content:center;padding:20px;';
        modal.innerHTML = `
            <div style="background:var(--bg-card);border:1px solid var(--border);border-radius:16px;padding:24px;max-width:600px;width:100%;max-height:80vh;overflow-y:auto;">
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:16px;">
                    <div style="font-weight:700;font-size:1rem;">选择要入库的知识点（${items.length} 条）</div>
                    <button onclick="document.getElementById('pendingDetailModal').remove()" style="background:none;border:none;color:var(--text-muted);cursor:pointer;font-size:1.2rem;">✕</button>
                </div>
                <div id="pendingItemChecks">${checkboxes}</div>
                <div style="display:flex;gap:10px;margin-top:16px;">
                    <button class="btn btn-primary" style="flex:1;" onclick="confirmSelectiveIngest('${pendingId}')">入库选中项</button>
                    <button class="btn btn-secondary" onclick="document.getElementById('pendingDetailModal').remove()">取消</button>
                </div>
            </div>`;
        document.body.appendChild(modal);
    } catch(e) {
        showToast('加载详情失败：' + e.message);
    }
}

function confirmSelectiveIngest(pendingId) {
    const checks = document.querySelectorAll('#pendingItemChecks input[type=checkbox]');
    const selected = Array.from(checks).filter(c => c.checked).map(c => parseInt(c.dataset.idx));
    if (!selected.length) { showToast('请至少选择一条'); return; }
    document.getElementById('pendingDetailModal').remove();
    approveRecord(pendingId, selected);
}
