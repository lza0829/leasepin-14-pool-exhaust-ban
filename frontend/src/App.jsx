import React, { useCallback, useEffect, useState } from 'react'

const PAGES = ["址笺眉", "网段匣", "发现笺", "租牒本", "续命轨", "争址阱", "主机谱", "址核位"]
const 同源页 = ["址笺眉", "网段匣", "租牒本", "址核位"]
const LIST_MAP = {
  网段匣: '网段匣',
  发现笺: '发现笺',
  租牒本: '租牒本',
  续命轨: '续命轨',
  争址阱: '争址阱',
  主机谱: '主机谱',
  址核位: null,
  址笺眉: null,
}

function 读错(err) {
  let raw = err?.message || String(err || '')
  if (raw.startsWith('Error: ')) raw = raw.slice(7)
  try {
    const j = JSON.parse(raw)
    const d = j.detail
    if (typeof d === 'string') {
      if (d === 'Not Found') return '接口不存在或路径写错了'
      return d
    }
    if (Array.isArray(d) && d[0]?.msg) return d.map((x) => x.msg).join('；')
    if (j.错码) return String(j.错码)
  } catch (_) { /* 非 JSON */ }
  if (/not found/i.test(raw)) return '接口不存在或路径写错了'
  return raw || '请求失败'
}

async function api(path, opts) {
  const r = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...opts,
  })
  if (!r.ok) throw new Error(await r.text())
  return r.json()
}

function 回执文案(path, r) {
  if (!r || typeof r !== 'object') return String(r)
  if (r.ok === false) return `未成：${r.错码 || '未知原因'}`
  if (path.includes('址面卸净')) return '址面已卸净。租牒与主机谱归空，满池闸钉与满池证一并回空。'
  if (path.includes('开匣划段')) return `网段 ${r.段号 || ''} 已开。`
  if (path.includes('塞入发现笺')) return `发现笺 ${r.笺号 || ''} 待应答。`
  if (path.includes('签发租牒')) return `已发租 ${r.牒号 || ''} → ${r.地址 || '—'}（水位 ${r.已用 ?? '—'}/${r.上限 ?? '—'}${r.证号 ? `，满池证 ${r.证号}` : ''}）`
  if (path.includes('延牒加代')) return `续成世代 ${r.租约世代 ?? '—'}。`
  if (path.includes('收牒还址')) return `已释放 ${r.牒号 || ''}，地址还池，水位可回翻。`
  if (path.includes('记入争址阱')) return `争址阱 ${r.阱号 || ''} 已开。`
  if (path.includes('合阱收址')) return `争址已收 ${r.阱号 || ''}。`
  if (path.includes('发址砍半票')) return '已打砍半脏票，址核位会未齐。'
  if (path.includes('满池开匣')) return `满池闸已挂：${r.段号 || ''}，上限 ${r.上限 ?? '—'}（料袋 ${r.料袋 || ''}）。`
  if (path.includes('满池种顶')) return `seed 已用触顶：${r.已用 ?? '—'}/${r.上限 ?? '—'}，满池证 ${r.证号 || '—'}。`
  if (path.includes('满池半截注入')) return `已注入半截证 ${r.注入证号 || ''}（pool_exh_torn 残料），待清。`
  if (path.includes('满池半截清')) return `半截证已清：${(r.清掉 || []).join('、') || '无残行'}。`
  if (path.includes('满池证抽除')) return `已抽除满池证 ${r.删除 ?? 0} 行——缺证时水位闸仍红。`
  if (path.includes('满池导出')) return `已导出水位：已用 ${r.已用 ?? '—'} / 上限 ${r.上限 ?? '—'}，证 ${r.证号 || '无'}。`
  return '操作完成。'
}

function 灯态(闸) {
  if (!闸) return { cls: 'lamp-gray', text: '满池闸读取中…' }
  if (!闸.挂闸) return { cls: 'lamp-gray', text: '未挂满池闸（旧段链不设限）' }
  if (闸.耗尽) return { cls: 'lamp-red', text: `耗尽 · 拒签（${闸.已用}/${闸.上限}）` }
  return { cls: 'lamp-green', text: `可签（${闸.已用}/${闸.上限}）` }
}

function 满池闸卡({ 闸, 证景 }) {
  const 灯 = 灯态(闸)
  const 当前 = 证景?.当前 || 闸?.满池证 || null
  const 链 = 证景?.链 || []
  const 半截 = 证景?.半截 || 闸?.半截 || []
  return (
    <section className="panel gate-panel" aria-label="满池闸同源水位与满池证">
      <h2>满池闸 · 同源水位与满池证</h2>
      <div className={`lamp ${灯.cls}`} data-testid="满池灯">
        <span className="lampdot" />
        <strong data-testid="满池灯文">{灯.text}</strong>
        <span className="lamp权威">唯一权威：水位灯（已用计数 vs 段钉上限）；满池证号链只作证据，不参与放行</span>
      </div>

      <div className="certgrid">
        <div className="cell" data-testid="格-段号">段号 <strong>{闸?.挂闸 ? 闸.段号 : '—'}</strong></div>
        <div className="cell" data-testid="格-已用">已用 <strong>{闸?.挂闸 ? 闸.已用 : '—'}</strong></div>
        <div className="cell" data-testid="格-上限">上限 <strong>{闸?.挂闸 ? 闸.上限 : '—'}</strong></div>
        <div className="cell" data-testid="格-证号">满池证号 <strong>{闸?.证号 || '（证栏空白）'}</strong></div>
        <div className="cell">证有无 <strong>{闸?.挂闸 ? (闸.证有无 ? '有' : '无') : '—'}</strong></div>
        <div className="cell">地址余量 <strong>{闸?.挂闸 ? 闸.地址余 : '—'}</strong></div>
      </div>

      {当前 ? (
        <div className="certcard" data-testid="满池证卡">
          <div className="certtitle">满池证 {当前.证号}
            <span className="certseg">段号同屏：{当前.段号}</span>
          </div>
          <div className="certgrid">
            <div className="cell">证号 <strong>{当前.证号}</strong></div>
            <div className="cell">段号 <strong>{当前.段号}</strong></div>
            <div className="cell">已用 <strong>{当前.已用}</strong></div>
            <div className="cell">上限 <strong>{当前.上限}</strong></div>
            <div className="cell">链序 <strong>{当前.链序}</strong></div>
            <div className="cell">前证号 <strong>{当前.前证号 || '—（链首）'}</strong></div>
          </div>
        </div>
      ) : (
        <p className="empty certblank" data-testid="满池证空白">满池证栏空白：耗尽时此处必须有证；若水位已触顶而无证，签发仍按水位红。</p>
      )}

      {半截.length ? (
        <div className="tornwarn" data-testid="半截告警">
          检出半截残证（不采信、不抬活）：
          {半截.map((b) => <span key={b.证号} className="tornitem">{b.证号}（{b.原因}）</span>)}
          <span className="tornhint">点「清半截证」清除。</span>
        </div>
      ) : null}

      {链.length ? (
        <table className="chaintable">
          <thead>
            <tr><th>证号</th><th>段号</th><th>链序</th><th>前证号</th><th>已用</th><th>上限</th><th>校验</th></tr>
          </thead>
          <tbody>
            {链.map((c) => (
              <tr key={c.证号} className={c.有效 ? '' : 'tornrow'}>
                <td>{c.证号}</td><td>{c.段号}</td><td>{c.链序}</td>
                <td>{c.前证号 || '—'}</td><td>{c.已用}</td><td>{c.上限}</td>
                <td>{c.有效 ? '全' : `半截：${c.原因}`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
    </section>
  )
}

export default function App() {
  const [page, setPage] = useState('址笺眉')
  const [概, set概] = useState(null)
  const [rows, setRows] = useState([])
  const [核, set核] = useState(null)
  const [闸, set闸] = useState(null)
  const [证景, set证景] = useState(null)
  const [msg, setMsg] = useState('')
  const [bad, setBad] = useState(false)

  const refresh = useCallback(async () => {
    const g = await api('/api/址况览')
    set概(g)
    try {
      set闸(await api('/api/满池闸'))
      set证景(await api('/api/满池证'))
    } catch (_) {
      set闸(null)
      set证景(null)
    }
    if (page === '址核位') {
      set核(await api('/api/址核位'))
      setRows([])
    } else if (LIST_MAP[page]) {
      setRows(await api('/api/列表/' + LIST_MAP[page]))
      set核(null)
    } else {
      setRows([])
      set核(null)
    }
  }, [page])

  useEffect(() => {
    refresh()
      .then(() => { setBad(false) })
      .catch((e) => { setBad(true); setMsg(读错(e)) })
  }, [refresh])

  async function act(path, body) {
    setMsg('')
    setBad(false)
    try {
      const r = await api(path, { method: 'POST', body: body ? JSON.stringify(body) : undefined })
      const 未成 = r && typeof r === 'object' && r.ok === false
      setBad(!!未成)
      setMsg(回执文案(path, r))
      await refresh()
    } catch (e) {
      setBad(true)
      setMsg(读错(e))
    }
  }

  const cols = rows[0] ? Object.keys(rows[0]) : []
  const 灯 = 灯态(闸)

  return (
    <div className="app">
      <header className="hero">
        <h1 className="brand">址钉</h1>
        <p className="tagline">划池、签发租牒、续释与争址收回；租牒与在线主机同票可核。满池拒发：水位见底即红，满池证同刻可翻。</p>
      </header>

      <nav className="chips" aria-label="主链导航">
        {PAGES.map((p) => (
          <button key={p} className={`chip${page === p ? ' active' : ''}`} onClick={() => setPage(p)}>
            {p}
          </button>
        ))}
      </nav>

      <main className="main">
        <section className="panel">
          <h2>水位</h2>
          <div className="stats">
            <div className="stat"><b>{概?.段开 ?? '—'}</b><span>段开</span></div>
            <div className="stat"><b>{概?.笺答 ?? '—'}</b><span>笺答</span></div>
            <div className="stat"><b>{概?.牒活 ?? '—'}</b><span>牒活</span></div>
            <div className="stat"><b>{概?.续成 ?? '—'}</b><span>续成</span></div>
            <div className="stat"><b>{概?.阱收 ?? '—'}</b><span>阱收</span></div>
            <div className="stat"><b>{概?.机在 ?? '—'}</b><span>机在</span></div>
            <div className={`stat stat-lamp ${灯.cls}`} data-testid="顶部满池水位">
              <b>{闸?.挂闸 ? `${闸.已用}/${闸.上限}` : '—'}</b>
              <span>满池水位 · {闸?.挂闸 ? (闸.耗尽 ? '耗尽拒签' : '可签') : '未挂闸'}</span>
            </div>
          </div>
        </section>

        {同源页.includes(page) ? <满池闸卡 闸={闸} 证景={证景} /> : null}

        <section className="panel">
          <h2>{page}</h2>
          <div className="actions">
            <button className="act" onClick={() => act('/api/址面卸净')}>址面卸净</button>
            <button className="act" onClick={() => act('/api/开匣划段', { 段号: '段甲' })}>开匣划段(段甲)</button>
            <button className="act" onClick={() => act('/api/塞入发现笺', { 主机指纹: '机甲' })}>塞入发现笺</button>
            <button className="act" onClick={() => act('/api/签发租牒')}>签发租牒</button>
            <button className="act" onClick={() => act('/api/延牒加代')}>延牒加代</button>
            <button className="act" onClick={() => act('/api/收牒还址')}>收牒还址</button>
            <button className="act" onClick={() => act('/api/记入争址阱')}>记入争址阱</button>
            <button className="act" onClick={() => act('/api/合阱收址')}>合阱收址</button>
            <button className="act warn" onClick={() => act('/api/发址砍半票')}>发址砍半票</button>
            <span className="actsep" aria-hidden="true" />
            <button className="act gate" onClick={() => act('/api/满池开匣', { 料袋: 'pool_exh_ok' })}>满池开匣挂闸</button>
            <button className="act gate" onClick={() => act('/api/满池种顶', { 料袋: 'pool_exh_ok' })}>满池种顶(已用触顶)</button>
            <button className="act warn" onClick={() => act('/api/满池半截注入')}>注入半截证</button>
            <button className="act gate" onClick={() => act('/api/满池半截清')}>清半截证</button>
            <button className="act warn" onClick={() => act('/api/满池证抽除')}>抽除满池证</button>
          </div>
          {msg ? <div className={`msg${bad ? ' bad' : ' ok'}`} role="status">{msg}</div> : null}

          {page === '址核位' && 核 ? (
            <div className="核格">
              <div className="cell">核对位 <strong>{核.核对位}</strong></div>
              <div className="cell">段开 <strong>{核.段开}</strong></div>
              <div className="cell">牒活 <strong>{核.牒活}</strong></div>
              <div className="cell">机在 <strong>{核.机在}</strong></div>
              <div className="cell">砍半脏 <strong>{核.砍半脏 ? '是' : '否'}</strong></div>
              <div className="cell">段号 <strong>{核.段号 || '—'}</strong></div>
              <div className="cell">满池证有无 <strong>{核.满池证有无 ? '有' : '无'}</strong></div>
              <div className="cell">已用 <strong>{核.已用 ?? '—'}</strong></div>
              <div className="cell">上限 <strong>{核.上限 ?? '—'}</strong></div>
              <div className="cell">满池证号 <strong>{核.满池证号 || '（空白）'}</strong></div>
            </div>
          ) : null}

          {page === '址笺眉' ? (
            <p className="empty">从「满池开匣挂闸 → 满池种顶」可直接复现：柜员盯址笺眉，可签灯在耗尽时必转红；也可走「开匣划段(段甲) → 塞入发现笺 → 签发租牒」旧链。满池闸与网段匣、租牒本、址核位读同一份水位。</p>
          ) : null}

          {LIST_MAP[page] ? (
            rows.length ? (
              <table>
                <thead>
                  <tr>{cols.map((c) => <th key={c}>{c}</th>)}</tr>
                </thead>
                <tbody>
                  {rows.map((r, i) => (
                    <tr key={i} className={page === '租牒本' && r.段号 === '段满池' && r.态 === '活' ? 'poolrow' : ''}>
                      {cols.map((c) => <td key={c}>{String(r[c] ?? '')}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : <p className="empty">尚无行。</p>
          ) : null}
        </section>
      </main>
    </div>
  )
}
