/* 轻量进销存系统 - 前端单页应用（原生 JS，无构建步骤） */
(function () {
  'use strict';

  // ---------- 基础工具 ----------
  const $ = (selector, root = document) => root.querySelector(selector);
  const ROLE_LABEL = { admin: '管理员', staff: '库存员' };
  const ACTION_LABEL = {
    LOGIN: '登录', CHANGE_PASSWORD: '修改密码', USER_CREATE: '创建账号', USER_UPDATE: '修改账号',
    CATEGORY_CREATE: '新建分类', PRODUCT_CREATE: '新建商品', PRODUCT_UPDATE: '修改商品',
    PRODUCT_DISABLE: '停用商品', PRODUCT_ENABLE: '启用商品', STOCK_IN: '入库', STOCK_OUT: '出库',
  };

  // 所有接口返回的文本都会插入页面，统一转义防止 XSS
  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, (ch) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[ch]));
  }

  const state = {
    token: localStorage.getItem('token'),
    user: null,
    categories: [],
    trendDays: 7,
    query: {
      products: { page: 1, pageSize: 10 },
      movements: { page: 1, pageSize: 10 },
      logs: { page: 1, pageSize: 20 },
    },
  };

  async function api(path, options = {}) {
    const headers = { ...(state.token ? { Authorization: 'Bearer ' + state.token } : {}) };
    const config = { method: options.method || 'GET', headers };
    if (options.body !== undefined) {
      headers['Content-Type'] = 'application/json';
      config.body = JSON.stringify(options.body);
    }
    const res = await fetch('/api' + path, config);
    if (res.status === 401 && state.user) {
      logout();
      throw new Error('登录已过期，请重新登录');
    }
    if (res.status === 204) return null;
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.message || '请求失败（' + res.status + '）');
    return data;
  }

  function toast(message, type = 'success') {
    const node = document.createElement('div');
    node.className = 'toast ' + type;
    node.textContent = message;
    $('#toast-root').appendChild(node);
    setTimeout(() => node.remove(), 2600);
  }

  function reportError(err) {
    toast(err.message || '操作失败', 'error');
  }

  // ---------- 弹窗 ----------
  function openModal({ title, body, submitText = '确定', onSubmit, danger = false }) {
    const root = $('#modal-root');
    root.innerHTML =
      '<div class="modal-mask">' +
      '<form class="modal" id="modal-form"><h3>' + esc(title) + '</h3><div id="modal-body">' + body + '</div>' +
      '<div class="err" id="modal-error"></div>' +
      '<div class="actions"><button type="button" class="btn" id="modal-cancel">取消</button>' +
      '<button type="submit" class="btn primary' + (danger ? ' danger' : '') + '" id="modal-submit">' + esc(submitText) + '</button></div></form></div>';
    const onKey = (e) => { if (e.key === 'Escape') close(); };
    const close = () => { root.innerHTML = ''; document.removeEventListener('keydown', onKey); };
    $('#modal-cancel').onclick = close;
    $('.modal-mask').onclick = (e) => { if (e.target.classList.contains('modal-mask')) close(); };
    document.addEventListener('keydown', onKey);
    $('#modal-form').onsubmit = async (e) => {
      e.preventDefault();
      const button = $('#modal-submit');
      button.disabled = true;
      try {
        await onSubmit(new FormData(e.target), close);
      } catch (err) {
        $('#modal-error').textContent = err.message;
      } finally {
        button.disabled = false;
      }
    };
    const first = $('#modal-body input, #modal-body select');
    if (first) first.focus();
  }

  function pager(total, page, pageSize, onPage) {
    const pages = Math.max(1, Math.ceil(total / pageSize));
    return '<div class="pager">共 ' + total + ' 条，第 ' + page + ' / ' + pages + ' 页 ' +
      '<button class="btn sm" data-page="' + (page - 1) + '"' + (page <= 1 ? ' disabled' : '') + '>上一页</button>' +
      '<button class="btn sm" data-page="' + (page + 1) + '"' + (page >= pages ? ' disabled' : '') + '>下一页</button></div>';
  }

  // ---------- 登录 / 退出 ----------
  function showLogin() {
    $('#app-view').hidden = true;
    $('#login-view').hidden = false;
    $('#login-username').focus();
  }

  async function enterApp() {
    $('#login-view').hidden = true;
    $('#app-view').hidden = false;
    $('#user-name').textContent = state.user.display_name;
    $('#user-role').textContent = ROLE_LABEL[state.user.role] || state.user.role;
    state.categories = await api('/categories');
    renderNav();
    if (!location.hash || location.hash === '#/') location.hash = '#/dashboard';
    await route();
  }

  function logout() {
    state.token = null;
    state.user = null;
    localStorage.removeItem('token');
    showLogin();
  }

  $('#login-form').onsubmit = async (e) => {
    e.preventDefault();
    $('#login-error').textContent = '';
    $('#login-submit').disabled = true;
    try {
      const data = await api('/auth/login', {
        method: 'POST',
        body: { username: $('#login-username').value.trim(), password: $('#login-password').value },
      });
      state.token = data.token;
      state.user = data.user;
      localStorage.setItem('token', data.token);
      $('#login-password').value = '';
      await enterApp();
    } catch (err) {
      $('#login-error').textContent = err.message;
    } finally {
      $('#login-submit').disabled = false;
    }
  };

  $('#btn-logout').onclick = logout;

  $('#btn-pwd').onclick = () => openModal({
    title: '修改密码',
    body:
      '<div class="field" style="margin-bottom:12px"><label>原密码</label><input type="password" name="old_password" required></div>' +
      '<div class="field"><label>新密码（至少 6 位）</label><input type="password" name="new_password" minlength="6" required></div>',
    submitText: '保存',
    onSubmit: async (form) => {
      await api('/auth/change-password', { method: 'POST', body: Object.fromEntries(form) });
      toast('密码已更新，请重新登录');
      logout();
    },
  });

  // ---------- 路由 ----------
  const PAGES = {
    dashboard: { title: '仪表盘', render: renderDashboard },
    products: { title: '商品管理', render: renderProducts },
    movements: { title: '出入库', render: renderMovements },
    logs: { title: '操作日志', render: renderLogs, adminOnly: true },
    users: { title: '账号管理', render: renderUsers, adminOnly: true },
  };

  function currentPage() {
    const name = location.hash.replace(/^#\//, '');
    return PAGES[name] && (!PAGES[name].adminOnly || state.user.role === 'admin') ? name : 'dashboard';
  }

  function renderNav() {
    $('#nav').innerHTML = Object.keys(PAGES).map((name) => {
      if (PAGES[name].adminOnly && state.user.role !== 'admin') return '';
      return '<button class="nav-item" data-page="' + name + '">' + PAGES[name].title + '</button>';
    }).join('');
    $('#nav').onclick = (e) => {
      const button = e.target.closest('[data-page]');
      if (button) location.hash = '#/' + button.dataset.page;
    };
  }

  async function route() {
    if (!state.user) return;
    const name = currentPage();
    document.querySelectorAll('.nav-item').forEach((b) => b.classList.toggle('active', b.dataset.page === name));
    $('#page-title').textContent = PAGES[name].title;
    $('#page-actions').innerHTML = '';
    const body = $('#page-body');
    body.innerHTML = '<div class="empty">加载中...</div>';
    try {
      await PAGES[name].render(body);
    } catch (err) {
      body.innerHTML = '<div class="card empty">页面加载失败：' + esc(err.message) + '</div>';
    }
  }

  window.addEventListener('hashchange', route);

  // ---------- 仪表盘 ----------
  function statCard(label, value, unit, extra, warn) {
    return '<div class="stat' + (warn ? ' warn' : '') + '"><div class="label">' + label + '</div>' +
      '<div class="value">' + value + (unit ? '<small>' + unit + '</small>' : '') + '</div>' +
      (extra ? '<div class="hint">' + extra + '</div>' : '') + '</div>';
  }

  function trendChart(data) {
    const W = 640, H = 250, left = 44, right = 10, top = 10, bottom = 30;
    const plotW = W - left - right, plotH = H - top - bottom;
    const max = Math.max(10, ...data.map((d) => Math.max(d.in_qty, d.out_qty)));
    const group = plotW / data.length;
    const bw = Math.max(4, Math.min(18, group * 0.34));
    const grid = [0, 0.25, 0.5, 0.75, 1].map((t) => {
      const y = top + plotH - t * plotH;
      return '<line class="grid" x1="' + left + '" x2="' + (W - right) + '" y1="' + y.toFixed(1) + '" y2="' + y.toFixed(1) + '"/>' +
        '<text class="tick" x="' + (left - 6) + '" y="' + (y + 4).toFixed(1) + '" text-anchor="end">' + Math.round(max * t) + '</text>';
    }).join('');
    const bar = (value, x, color) => {
      const h = Math.round((value / max) * plotH);
      return '<rect x="' + x.toFixed(1) + '" y="' + (top + plotH - h) + '" width="' + bw.toFixed(1) + '" height="' + h +
        '" rx="2" fill="' + color + '"><title>' + value + '</title></rect>';
    };
    const skip = data.length > 14 ? 2 : 1;
    const bars = data.map((d, i) => {
      const x = left + i * group + (group - bw * 2 - 4) / 2;
      const center = left + i * group + group / 2;
      const label = i % skip !== 0 ? '' : '<text class="tick" x="' + center.toFixed(1) + '" y="' + (H - 10) + '" text-anchor="middle">' + esc(d.date.slice(5)) + '</text>';
      return bar(d.in_qty, x, '#2f6fed') + bar(d.out_qty, x + bw + 4, '#f59e0b') + label;
    }).join('');
    return '<svg class="chart" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="出入库趋势图">' + grid + bars + '</svg>' +
      '<div class="legend"><span><i class="dot in"></i>入库</span><span><i class="dot out"></i>出库</span></div>';
  }

  function donutChart(items) {
    const colors = ['#2f6fed', '#22a06b', '#f59e0b', '#8b5cf4', '#ec4899', '#14b8a6'];
    const C = 2 * Math.PI * 60;
    const total = items.reduce((sum, item) => sum + item.quantity, 0);
    let offset = 0;
    const rings = items.map((item, i) => {
      const len = (item.quantity / total) * C;
      const ring = '<circle cx="80" cy="80" r="60" fill="none" stroke="' + colors[i % colors.length] + '" stroke-width="22" stroke-dasharray="' +
        Math.max(len - 2, 0.5).toFixed(2) + ' ' + C.toFixed(2) + '" stroke-dashoffset="' + (-offset).toFixed(2) + '" transform="rotate(-90 80 80)"><title>' + esc(item.category) + '：' + item.quantity + '</title></circle>';
      offset += len;
      return ring;
    }).join('');
    const legend = items.map((item, i) =>
      '<div><i style="background:' + colors[i % colors.length] + '"></i>' + esc(item.category) +
      '<span>' + item.quantity + '（' + Math.round((item.quantity / total) * 100) + '%）</span></div>').join('');
    return '<div class="donut-wrap"><svg width="160" height="160" viewBox="0 0 160 160">' + rings +
      '<text x="80" y="76" text-anchor="middle" font-size="12" fill="#6b7280">库存总量</text>' +
      '<text x="80" y="96" text-anchor="middle" font-size="20" font-weight="700">' + total + '</text></svg>' +
      '<div class="donut-legend" style="flex:1">' + legend + '</div></div>';
  }

  async function renderDashboard(el) {
    const [summary, share] = await Promise.all([api('/dashboard/summary'), api('/dashboard/category-share')]);
    el.innerHTML =
      '<div class="stats">' +
      statCard('在售商品', summary.sku_count, '种') +
      statCard('库存总量', summary.total_quantity, '件') +
      statCard('库存金额（成本）', summary.stock_value.toLocaleString('zh-CN', { maximumFractionDigits: 2 }), '元') +
      statCard('库存预警', summary.low_stock_count, '种', '库存 ≤ 安全库存', summary.low_stock_count > 0) +
      statCard('今日入库', summary.in_today, '件') +
      statCard('今日出库', summary.out_today, '件') +
      '</div>' +
      '<div class="grid-2">' +
      '<section class="card"><div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:14px"><h2 style="margin:0">出入库趋势</h2>' +
      '<div class="seg" id="trend-seg">' + [7, 14, 30].map((d) =>
        '<button type="button" data-days="' + d + '"' + (d === state.trendDays ? ' class="active"' : '') + '>' + d + ' 天</button>').join('') +
      '</div></div><div id="trend-chart"></div></section>' +
      '<section class="card"><h2>库存分类占比</h2><div id="share-chart"></div></section>' +
      '</div>' +
      '<section class="card"><h2>库存预警商品</h2><div id="low-stock"></div></section>';

    $('#share-chart').innerHTML = share.length ? donutChart(share) : '<div class="empty">暂无库存数据</div>';

    const drawTrend = async () => {
      const trend = await api('/dashboard/trend?days=' + state.trendDays);
      $('#trend-chart').innerHTML = trendChart(trend);
    };
    $('#trend-seg').onclick = async (e) => {
      const button = e.target.closest('[data-days]');
      if (!button) return;
      state.trendDays = Number(button.dataset.days);
      document.querySelectorAll('#trend-seg button').forEach((b) => b.classList.toggle('active', b === button));
      await drawTrend();
    };
    await drawTrend();

    const low = await api('/dashboard/low-stock?limit=10');
    $('#low-stock').innerHTML = low.length ? '<table><thead><tr><th>SKU</th><th>商品名称</th><th>分类</th><th>当前库存</th><th>安全库存</th><th>缺口</th><th></th></tr></thead><tbody>' +
      low.map((p) => '<tr><td>' + esc(p.sku) + '</td><td>' + esc(p.name) + '</td><td>' + esc(p.category_name) + '</td>' +
        '<td class="num">' + p.stock + '</td><td class="num">' + p.safety_stock + '</td>' +
        '<td class="num"><span class="tag low">' + (p.safety_stock - p.stock) + '</span></td>' +
        '<td><button class="btn sm primary" data-stock-in="' + p.id + '">补货入库</button></td></tr>').join('') +
      '</tbody></table>' : '<div class="empty">所有商品库存充足</div>';
    $('#low-stock').onclick = (e) => {
      const button = e.target.closest('[data-stock-in]');
      if (button) openStockModal(Number(button.dataset.stockIn), 'IN');
    };
  }

  // ---------- 商品 ----------
  async function loadCategories() {
    state.categories = await api('/categories');
    return state.categories;
  }

  function categoryOptions(selected) {
    return state.categories.map((c) => '<option value="' + c.id + '"' + (c.id === selected ? ' selected' : '') + '>' + esc(c.name) + '</option>').join('');
  }

  async function renderProducts(el) {
    const q = state.query.products;
    const admin = state.user.role === 'admin';
    await loadCategories();
    el.innerHTML =
      '<div class="card"><div class="toolbar">' +
      '<input type="text" id="p-keyword" placeholder="商品名称 / SKU" value="' + esc(q.keyword || '') + '">' +
      '<select id="p-category"><option value="">全部分类</option>' + categoryOptions(Number(q.categoryId)) + '</select>' +
      '<label class="check"><input type="checkbox" id="p-low"' + (q.lowStock ? ' checked' : '') + '>只看预警</label>' +
      (admin ? '<label class="check"><input type="checkbox" id="p-disabled"' + (q.includeDisabled ? ' checked' : '') + '>含已停用</label>' : '') +
      '<button class="btn" id="p-search">查询</button>' +
      '</div><div id="p-table"></div></div>';

    if (admin) {
      $('#page-actions').innerHTML = '<button class="btn primary" id="p-add">新建商品</button>' +
        '<button class="btn" id="p-add-category" style="margin-left:8px">新建分类</button>';
      $('#p-add').onclick = () => openProductModal();
      $('#p-add-category').onclick = () => openCategoryModal();
    }

    const search = () => {
      Object.assign(q, {
        page: 1,
        keyword: $('#p-keyword').value.trim() || undefined,
        categoryId: Number($('#p-category').value) || undefined,
        lowStock: $('#p-low').checked,
        includeDisabled: admin && $('#p-disabled').checked,
      });
      loadTable();
    };
    $('#p-search').onclick = search;
    $('#p-keyword').onkeydown = (e) => { if (e.key === 'Enter') search(); };
    $('#p-low').onchange = search;
    if (admin) $('#p-disabled').onchange = search;

    async function loadTable() {
      const params = new URLSearchParams({ page: q.page, page_size: q.pageSize });
      if (q.keyword) params.set('keyword', q.keyword);
      if (q.categoryId) params.set('category_id', q.categoryId);
      if (q.lowStock) params.set('low_stock', 'true');
      if (q.includeDisabled) params.set('include_disabled', 'true');
      const data = await api('/products?' + params);
      const target = $('#p-table');
      if (!target) return;
      target.innerHTML = data.items.length
        ? '<table><thead><tr><th>SKU</th><th>商品名称</th><th>分类</th><th>单位</th><th>采购价</th><th>销售价</th><th>库存</th><th>安全库存</th><th>状态</th>' + (admin ? '<th>操作</th>' : '<th></th>') + '</tr></thead><tbody>' +
          data.items.map((p) => {
            const status = !p.is_active ? '<span class="tag off">已停用</span>'
              : p.is_low_stock ? '<span class="tag low">库存预警</span>' : '<span class="tag ok">正常</span>';
            const actions = admin
              ? '<button class="btn sm" data-edit="' + p.id + '">编辑</button>' +
                (p.is_active
                  ? '<button class="btn sm danger" data-disable="' + p.id + '">停用</button><button class="btn sm primary" data-in="' + p.id + '">入库</button><button class="btn sm" data-out="' + p.id + '" data-stock="' + p.stock + '">出库</button>'
                  : '<button class="btn sm" data-enable="' + p.id + '">启用</button>')
              : '<button class="btn sm primary" data-in="' + p.id + '">入库</button><button class="btn sm" data-out="' + p.id + '" data-stock="' + p.stock + '">出库</button>';
            return '<tr><td>' + esc(p.sku) + '</td><td>' + esc(p.name) + '</td><td>' + esc(p.category_name) + '</td><td>' + esc(p.unit) + '</td>' +
              '<td class="num">' + p.cost_price + '</td><td class="num">' + p.sale_price + '</td>' +
              '<td class="num"><b>' + p.stock + '</b></td><td class="num">' + p.safety_stock + '</td><td>' + status + '</td><td>' + actions + '</td></tr>';
          }).join('') + '</tbody></table>' + pager(data.total, data.page, data.page_size)
        : '<div class="empty">没有符合条件的商品</div>';
    }
    await loadTable();

    el.onclick = async (e) => {
      const button = e.target.closest('button');
      if (!button) return;
      try {
        if (button.dataset.page) { q.page = Number(button.dataset.page); await loadTable(); return; }
        if (button.dataset.in) return openStockModal(Number(button.dataset.in), 'IN');
        if (button.dataset.out) return openStockModal(Number(button.dataset.out), 'OUT');
        if (button.dataset.edit) return openProductModal(Number(button.dataset.edit));
        if (button.dataset.disable || button.dataset.enable) {
          const disable = Boolean(button.dataset.disable);
          const id = Number(button.dataset.disable || button.dataset.enable);
          const verb = disable ? '停用' : '启用';
          await api('/products/' + id + (disable ? '' : '/enable'), { method: disable ? 'DELETE' : 'POST' });
          toast('商品已' + verb);
          await loadTable();
        }
      } catch (err) { reportError(err); }
    };
  }

  function openCategoryModal() {
    openModal({
      title: '新建商品分类',
      body: '<div class="field"><label>分类名称</label><input name="name" maxlength="30" required></div>',
      submitText: '创建',
      onSubmit: async (form) => {
        await api('/categories', { method: 'POST', body: { name: form.get('name').trim() } });
        toast('分类已创建');
        await route();
      },
    });
  }

  function openProductModal(productId) {
    const isEdit = Boolean(productId);
    const submit = async (form) => {
      const body = {
        sku: form.get('sku').trim(), name: form.get('name').trim(), category_id: Number(form.get('category_id')),
        unit: form.get('unit').trim(), cost_price: Number(form.get('cost_price')), sale_price: Number(form.get('sale_price')),
        safety_stock: Number(form.get('safety_stock')),
      };
      await api(isEdit ? '/products/' + productId : '/products', { method: isEdit ? 'PUT' : 'POST', body });
      toast(isEdit ? '商品已更新' : '商品已创建');
      await route();
    };
    if (!isEdit) return openModal({
      title: '新建商品',
      body: productForm({}, '创建'),
      submitText: '创建',
      onSubmit: submit,
    });
    api('/products/' + productId).then((p) => openModal({
      title: '编辑商品：' + p.name,
      body: productForm(p, '保存'),
      submitText: '保存',
      onSubmit: submit,
    })).catch(reportError);
  }

  function productForm(p, _submitText) {
    return '<div class="form-grid">' +
      '<div class="field"><label>SKU</label><input name="sku" maxlength="32" value="' + esc(p.sku) + '" required></div>' +
      '<div class="field"><label>商品名称</label><input name="name" maxlength="100" value="' + esc(p.name) + '" required></div>' +
      '<div class="field"><label>分类</label><select name="category_id">' + categoryOptions(p.category_id) + '</select></div>' +
      '<div class="field"><label>计量单位</label><input name="unit" maxlength="10" value="' + esc(p.unit || '件') + '" required></div>' +
      '<div class="field"><label>采购价（元）</label><input name="cost_price" type="number" min="0" step="0.01" value="' + esc(p.cost_price) + '" required></div>' +
      '<div class="field"><label>销售价（元）</label><input name="sale_price" type="number" min="0" step="0.01" value="' + esc(p.sale_price) + '" required></div>' +
      '<div class="field full"><label>安全库存（库存不高于该值时触发预警）</label><input name="safety_stock" type="number" min="0" step="1" value="' + esc(p.safety_stock) + '" required></div>' +
      '</div>';
  }

  function openStockModal(productId, type) {
    api('/products/' + productId).then((p) => {
      const isIn = type === 'IN';
      openModal({
        title: (isIn ? '入库：' : '出库：') + p.name,
        body: '<p class="hint" style="margin:0 0 14px">当前库存 <b>' + p.stock + '</b> ' + esc(p.unit) + '，安全库存 ' + p.safety_stock + ' ' + esc(p.unit) + '</p>' +
          '<div class="form-grid">' +
          '<div class="field"><label>数量</label><input name="quantity" type="number" min="1" step="1" required></div>' +
          '<div class="field"><label>单价（元）</label><input name="unit_price" type="number" min="0" step="0.01" placeholder="默认 ' + (isIn ? p.cost_price : p.sale_price) + '"></div>' +
          '<div class="field full"><label>备注</label><input name="remark" maxlength="200" placeholder="选填"></div>' +
          '</div>',
        submitText: isIn ? '确认入库' : '确认出库',
        onSubmit: async (form) => {
          const body = {
            product_id: p.id, type: type, quantity: Number(form.get('quantity')), remark: form.get('remark').trim(),
          };
          if (form.get('unit_price') !== '') body.unit_price = Number(form.get('unit_price'));
          const res = await api('/movements', { method: 'POST', body });
          toast(res.message + '，当前库存 ' + res.stock);
          await route();
        },
      });
    }).catch(reportError);
  }

  // ---------- 出入库 ----------
  async function renderMovements(el) {
    const q = state.query.movements;
    const [products] = await Promise.all([api('/products?page_size=100'), loadCategories()]);
    el.innerHTML =
      '<div class="card"><h2>登记出入库</h2>' +
      '<form id="mv-form" class="toolbar">' +
      '<div class="seg" id="mv-type"><button type="button" data-type="IN" class="active">入库</button><button type="button" data-type="OUT">出库</button></div>' +
      '<select name="product_id" id="mv-product" style="min-width:220px" required><option value="">选择商品</option>' +
      products.items.map((p) => '<option value="' + p.id + '">' + esc(p.name) + '（库存 ' + p.stock + '）</option>').join('') + '</select>' +
      '<input name="quantity" type="number" min="1" placeholder="数量" style="width:110px" required>' +
      '<input name="unit_price" type="number" min="0" step="0.01" placeholder="单价" style="width:110px">' +
      '<input name="remark" maxlength="200" placeholder="备注">' +
      '<button class="btn primary" type="submit" id="mv-submit">确认入库</button>' +
      '</form><div class="err" id="mv-error"></div></div>' +
      '<div class="card"><div class="toolbar">' +
      '<select id="mv-filter-type"><option value="">全部类型</option><option value="IN"' + (q.type === 'IN' ? ' selected' : '') + '>入库</option><option value="OUT"' + (q.type === 'OUT' ? ' selected' : '') + '>出库</option></select>' +
      '<input type="date" id="mv-start" value="' + esc(q.start || '') + '">' +
      '<span style="color:var(--muted)">至</span><input type="date" id="mv-end" value="' + esc(q.end || '') + '">' +
      '<button class="btn" id="mv-search">查询</button>' +
      '<button class="btn" id="mv-export">导出 CSV</button>' +
      '</div><div id="mv-table"></div></div>';

    let type = 'IN';
    $('#mv-type').onclick = (e) => {
      const button = e.target.closest('[data-type]');
      if (!button) return;
      type = button.dataset.type;
      document.querySelectorAll('#mv-type button').forEach((b) => b.classList.toggle('active', b === button));
      $('#mv-submit').textContent = type === 'IN' ? '确认入库' : '确认出库';
    };
    $('#mv-form').onsubmit = async (e) => {
      e.preventDefault();
      const form = new FormData(e.target);
      $('#mv-error').textContent = '';
      const body = { product_id: Number(form.get('product_id')), type: type, quantity: Number(form.get('quantity')), remark: form.get('remark').trim() };
      if (form.get('unit_price') !== '') body.unit_price = Number(form.get('unit_price'));
      try {
        const res = await api('/movements', { method: 'POST', body });
        toast(res.message + '，当前库存 ' + res.stock);
        e.target.reset();
        await renderMovements(el);
      } catch (err) { $('#mv-error').textContent = err.message; }
    };

    async function loadTable() {
      const params = new URLSearchParams({ page: q.page, page_size: q.pageSize });
      if (q.type) params.set('type', q.type);
      if (q.start) params.set('start', q.start);
      if (q.end) params.set('end', q.end);
      const data = await api('/movements?' + params);
      $('#mv-table').innerHTML = data.items.length
        ? '<table><thead><tr><th>时间</th><th>类型</th><th>商品</th><th>数量</th><th>单价</th><th>金额</th><th>库存变化</th><th>操作人</th><th>备注</th></tr></thead><tbody>' +
          data.items.map((m) => '<tr><td>' + esc(m.created_at) + '</td><td><span class="tag ' + (m.type === 'IN' ? 'in' : 'out') + '">' + (m.type === 'IN' ? '入库' : '出库') + '</span></td>' +
            '<td>' + esc(m.sku) + ' ' + esc(m.product_name) + '</td><td class="num">' + m.quantity + '</td>' +
            '<td class="num">' + m.unit_price + '</td><td class="num">' + m.amount.toFixed(2) + '</td>' +
            '<td class="num">' + m.stock_before + ' → <b>' + m.stock_after + '</b></td><td>' + esc(m.operator) + '</td><td>' + esc(m.remark) + '</td></tr>').join('') +
          '</tbody></table>' + pager(data.total, data.page, data.page_size)
        : '<div class="empty">暂无出入库记录</div>';
    }
    await loadTable();

    const filterUrl = () => {
      const params = new URLSearchParams();
      if (q.type) params.set('type', q.type);
      if (q.start) params.set('start', q.start);
      if (q.end) params.set('end', q.end);
      return params.toString();
    };
    $('#mv-search').onclick = async () => {
      Object.assign(q, { page: 1, type: $('#mv-filter-type').value, start: $('#mv-start').value, end: $('#mv-end').value });
      try { await loadTable(); } catch (err) { reportError(err); }
    };
    $('#mv-export').onclick = async () => {
      Object.assign(q, { type: $('#mv-filter-type').value, start: $('#mv-start').value, end: $('#mv-end').value });
      try {
        const query = filterUrl();
        const res = await fetch('/api/movements/export' + (query ? '?' + query : ''), { headers: { Authorization: 'Bearer ' + state.token } });
        if (!res.ok) throw new Error('导出失败（' + res.status + '）');
        const url = URL.createObjectURL(await res.blob());
        const link = document.createElement('a');
        link.href = url;
        link.download = '出入库流水.csv';
        link.click();
        URL.revokeObjectURL(url);
      } catch (err) { reportError(err); }
    };
    el.querySelector('#mv-table').onclick = async (e) => {
      const button = e.target.closest('[data-page]');
      if (!button || button.disabled) return;
      q.page = Number(button.dataset.page);
      try { await loadTable(); } catch (err) { reportError(err); }
    };
  }

  // ---------- 操作日志 ----------
  async function renderLogs(el) {
    const q = state.query.logs;
    el.innerHTML = '<div class="card"><div class="toolbar">' +
      '<input type="text" id="log-keyword" placeholder="按操作内容搜索" value="' + esc(q.keyword || '') + '" style="min-width:260px">' +
      '<button class="btn" id="log-search">查询</button></div><div id="log-table"></div></div>';
    async function loadTable() {
      const params = new URLSearchParams({ page: q.page, page_size: q.pageSize });
      if (q.keyword) params.set('keyword', q.keyword);
      const data = await api('/logs?' + params);
      $('#log-table').innerHTML = data.items.length
        ? '<table><thead><tr><th>时间</th><th>操作人</th><th>操作</th><th>详情</th><th>IP</th></tr></thead><tbody>' +
          data.items.map((l) => '<tr><td>' + esc(l.created_at) + '</td><td>' + esc(l.operator) + '</td>' +
            '<td>' + esc(ACTION_LABEL[l.action] || l.action) + '</td><td style="white-space:normal">' + esc(l.detail) + '</td><td>' + esc(l.ip) + '</td></tr>').join('') +
          '</tbody></table>' + pager(data.total, data.page, data.page_size)
        : '<div class="empty">暂无日志</div>';
    }
    $('#log-search').onclick = () => { q.page = 1; q.keyword = $('#log-keyword').value.trim(); loadTable().catch(reportError); };
    $('#log-keyword').onkeydown = (e) => { if (e.key === 'Enter') $('#log-search').click(); };
    await loadTable();
    el.onclick = (e) => {
      const button = e.target.closest('[data-page]');
      if (button && !button.disabled) { q.page = Number(button.dataset.page); loadTable().catch(reportError); }
    };
  }

  // ---------- 账号管理 ----------
  async function renderUsers(el) {
    const data = await api('/auth/users');
    $('#page-actions').innerHTML = '<button class="btn primary" id="u-add">新建账号</button>';
    $('#u-add').onclick = () => openUserModal();
    el.innerHTML = data.items.length
      ? '<div class="card"><table><thead><tr><th>账号</th><th>姓名</th><th>角色</th><th>状态</th><th>创建时间</th><th>操作</th></tr></thead><tbody>' +
        data.items.map((u) => '<tr><td>' + esc(u.username) + '</td><td>' + esc(u.display_name) + '</td>' +
          '<td><span class="tag' + (u.role === 'admin' ? ' admin' : '') + '">' + (ROLE_LABEL[u.role] || esc(u.role)) + '</span></td>' +
          '<td>' + (u.is_active ? '<span class="tag ok">启用</span>' : '<span class="tag off">已禁用</span>') + '</td>' +
          '<td>' + esc(u.created_at) + '</td>' +
          '<td><button class="btn sm" data-edit="' + u.id + '">编辑</button></td></tr>').join('') +
        '</tbody></table></div>'
      : '<div class="card empty">暂无账号</div>';
    el.onclick = (e) => {
      const button = e.target.closest('[data-edit]');
      if (button) openUserModal(data.items.find((u) => u.id === Number(button.dataset.edit)));
    };
  }

  function openUserModal(user) {
    const isEdit = Boolean(user);
    openModal({
      title: isEdit ? '编辑账号：' + user.username : '新建账号',
      body: '<div class="form-grid">' +
        (isEdit ? '<div class="field full"><label>账号</label><input value="' + esc(user.username) + '" disabled></div>' : '<div class="field"><label>账号（字母、数字、下划线）</label><input name="username" pattern="[A-Za-z0-9_]{2,32}" required></div><div class="field"><label>初始密码（至少 6 位）</label><input name="password" type="password" minlength="6" required></div>') +
        '<div class="field"><label>姓名</label><input name="display_name" maxlength="50" value="' + esc(user ? user.display_name : '') + '" required></div>' +
        '<div class="field"><label>角色</label><select name="role">' +
        ['staff', 'admin'].map((r) => '<option value="' + r + '"' + (user && user.role === r ? ' selected' : '') + '>' + ROLE_LABEL[r] + '</option>').join('') + '</select></div>' +
        (isEdit ? '<div class="field"><label>重置密码（不修改请留空）</label><input name="password" type="password" minlength="6"></div>' +
          '<div class="field"><label class="check"><input type="checkbox" name="is_active"' + (user.is_active ? ' checked' : '') + '>账号启用</label></div>' : '') +
        '</div>',
      submitText: isEdit ? '保存' : '创建',
      onSubmit: async (form) => {
        if (!isEdit) {
          await api('/auth/users', {
            method: 'POST',
            body: {
              username: form.get('username').trim(), password: form.get('password'),
              display_name: form.get('display_name').trim(), role: form.get('role'),
            },
          });
          toast('账号已创建');
        } else {
          const body = { display_name: form.get('display_name').trim(), role: form.get('role'), is_active: form.has('is_active') };
          if (form.get('password')) body.password = form.get('password');
          await api('/auth/users/' + user.id, { method: 'PUT', body });
          toast('账号已更新');
          if (user.id === state.user.id) state.user = await api('/auth/me');
        }
        await route();
      },
    });
  }

  // ---------- 启动 ----------
  (async function boot() {
    if (!state.token) return showLogin();
    try {
      state.user = await api('/auth/me');
      await enterApp();
    } catch (err) {
      // 令牌无效或已过期：清掉本地令牌，回到登录页
      logout();
      toast(err.message || '请重新登录', 'error');
    }
  })();
})();
