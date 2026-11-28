import React, { useState, useEffect } from 'react'
import {
  Shield,
  Search,
  Plus,
  RefreshCw,
  Ban,
  CheckCircle2,
  Trash2,
  Edit3,
  X,
  Server,
} from 'lucide-react'
import { IpBindingItem, RouterItem } from '../types'
import { api } from '../api'

interface IpBindingsPanelProps {
  routers: RouterItem[]
  refreshTick?: number
  onRefreshOverview?: () => void
}

export const IpBindingsPanel: React.FC<IpBindingsPanelProps> = ({
  routers,
  refreshTick = 0,
  onRefreshOverview,
}) => {
  const apiRouters = routers.filter((r) => r.method === 'api')
  const [items, setItems] = useState<IpBindingItem[]>([])
  const [loading, setLoading] = useState<boolean>(true)
  const [selectedRouter, setSelectedRouter] = useState<string>('all')
  const [searchQuery, setSearchQuery] = useState<string>('')
  const [toast, setToast] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState<boolean>(false)

  // Add modal state
  const [showAdd, setShowAdd] = useState<boolean>(false)
  const [newRouterId, setNewRouterId] = useState<string>(apiRouters[0]?.id ?? 'km222-3011')
  const [newComment, setNewComment] = useState<string>('')
  const [newMac, setNewMac] = useState<string>('')
  const [newAddress, setNewAddress] = useState<string>('')
  const [newType, setNewType] = useState<'bypassed' | 'regular' | 'blocked'>('bypassed')

  // Edit modal state
  const [editItem, setEditItem] = useState<IpBindingItem | null>(null)
  const [editComment, setEditComment] = useState<string>('')
  const [editType, setEditType] = useState<'bypassed' | 'regular' | 'blocked'>('bypassed')

  const showMsg = (ok: boolean, text: string) => {
    setToast({ ok, text })
    setTimeout(() => setToast(null), 5000)
  }

  const loadBindings = async () => {
    setLoading(true)
    try {
      const res = await api.getIpBindings(
        selectedRouter === 'all' ? undefined : selectedRouter,
        searchQuery
      )
      setItems(res.items || [])
    } catch (err) {
      console.error('Failed to load IP bindings:', err)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadBindings()
  }, [selectedRouter, refreshTick])

  const handleAdd = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!newMac.trim() && !newAddress.trim()) {
      showMsg(false, 'يجب إدخال عنوان MAC أو IP على الأقل')
      return
    }
    setBusy(true)
    try {
      const res = await api.addIpBinding({
        router_id: newRouterId || apiRouters[0]?.id || '',
        comment: newComment,
        mac_address: newMac,
        address: newAddress,
        type: newType,
      })
      showMsg(true, res.detail || 'تمت الإضافة بنجاح')
      setShowAdd(false)
      setNewComment('')
      setNewMac('')
      setNewAddress('')
      await loadBindings()
      if (onRefreshOverview) onRefreshOverview()
    } catch (err: any) {
      showMsg(false, err.message || 'تعذر إضافة المشترك')
    } finally {
      setBusy(false)
    }
  }

  const handleAction = async (
    item: IpBindingItem,
    action: 'enable' | 'disable' | 'remove'
  ) => {
    if (action === 'remove' && !window.confirm(`حذف "${item.comment || item.mac_address}" من IP Binding؟`)) {
      return
    }
    setBusy(true)
    try {
      const res = await api.ipBindingAction({
        router_id: item.router_id,
        item_id: item.id,
        action,
      })
      showMsg(true, res.detail || 'تم تنفيذ الإجراء بنجاح')
      await loadBindings()
      if (onRefreshOverview) onRefreshOverview()
    } catch (err: any) {
      showMsg(false, err.message || 'تعذر تنفيذ الإجراء')
    } finally {
      setBusy(false)
    }
  }

  const handleSaveEdit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!editItem) return
    setBusy(true)
    try {
      const res = await api.ipBindingAction({
        router_id: editItem.router_id,
        item_id: editItem.id,
        action: 'update',
        comment: editComment,
        type: editType,
      })
      showMsg(true, res.detail || 'تم التحديث بنجاح')
      setEditItem(null)
      await loadBindings()
    } catch (err: any) {
      showMsg(false, err.message || 'تعذر التحديث')
    } finally {
      setBusy(false)
    }
  }

  const typeBadge = (t: string) => {
    if (t === 'bypassed') {
      return (
        <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-950 text-emerald-300 border border-emerald-800">
          مستثنى (Bypassed)
        </span>
      )
    }
    if (t === 'blocked') {
      return (
        <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-rose-950 text-rose-300 border border-rose-800">
          محظور (Blocked)
        </span>
      )
    }
    return (
      <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-slate-800 text-slate-300 border border-slate-700">
        عادي (Regular)
      </span>
    )
  }

  return (
    <div className="bg-slate-900 border border-slate-800 rounded-2xl overflow-hidden shadow-lg">
      {/* Header & Controls */}
      <div className="p-4 border-b border-slate-800 flex flex-col lg:flex-row lg:items-center justify-between gap-3 bg-slate-900/60">
        <div className="flex items-center gap-2.5">
          <div className="w-8 h-8 rounded-xl bg-emerald-950 border border-emerald-800/80 flex items-center justify-center">
            <Shield className="w-4 h-4 text-emerald-400" />
          </div>
          <div>
            <h3 className="text-sm font-bold text-slate-100 flex items-center gap-2">
              <span>المستثنون من الهوتسبوت (IP Binding)</span>
              <span className="px-2 py-0.5 rounded-full bg-emerald-950 text-emerald-300 border border-emerald-800/80 text-xs font-mono">
                {items.length}
              </span>
            </h3>
            <p className="text-[11px] text-slate-400">
              إدارة كاملة للمشتركين المضافين في IP Binding مع أسمائهم وحالتهم
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            value={selectedRouter}
            onChange={(e) => setSelectedRouter(e.target.value)}
            className="bg-slate-950 border border-slate-700 rounded-xl px-3 py-1.5 text-xs text-slate-200 focus:outline-none focus:border-cyan-500"
          >
            <option value="all">كل الراوترات</option>
            {apiRouters.map((r) => (
              <option key={r.id} value={r.id}>
                {r.name}
              </option>
            ))}
          </select>

          <form
            onSubmit={(e) => {
              e.preventDefault()
              loadBindings()
            }}
            className="flex items-center gap-1.5"
          >
            <input
              type="text"
              placeholder="ابحث بالاسم أو MAC أو IP..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="bg-slate-950 border border-slate-700 rounded-xl px-3 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:outline-none focus:border-cyan-500 w-44 sm:w-52"
            />
            <button
              type="submit"
              className="p-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300 hover:text-white transition"
            >
              <Search className="w-3.5 h-3.5" />
            </button>
          </form>

          <button
            onClick={loadBindings}
            disabled={loading}
            className="p-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300 hover:text-cyan-400 transition"
            title="تحديث"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin text-cyan-400' : ''}`} />
          </button>

          <button
            onClick={() => {
              if (apiRouters[0] && !newRouterId) setNewRouterId(apiRouters[0].id)
              setShowAdd(true)
            }}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold transition"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>إضافة مشترك</span>
          </button>
        </div>
      </div>

      {toast && (
        <div
          className={`mx-4 mt-3 px-4 py-2.5 rounded-xl border text-xs font-medium flex items-center justify-between ${
            toast.ok
              ? 'bg-emerald-950/70 border-emerald-800 text-emerald-200'
              : 'bg-rose-950/70 border-rose-800 text-rose-200'
          }`}
        >
          <span>{toast.text}</span>
          <button onClick={() => setToast(null)} className="p-1 hover:opacity-75">
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {/* Mobile Cards View */}
      <div className="md:hidden divide-y divide-slate-800/70">
        {items.length > 0 ? (
          items.map((item) => (
            <div key={`${item.router_id}:${item.id}`} className="p-4 space-y-2.5 bg-slate-900/40">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="text-sm font-bold text-slate-100">
                    {item.comment || 'بدون اسم'}
                  </div>
                  <div className="text-[11px] text-slate-400 mt-0.5">{item.router_name}</div>
                </div>
                <div className="flex flex-col items-end gap-1">
                  {typeBadge(item.type)}
                  {item.disabled && (
                    <span className="text-[10px] text-amber-400 font-mono">معطّل</span>
                  )}
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2 text-[11px] bg-slate-950/60 p-2.5 rounded-xl border border-slate-800/70">
                <div>
                  <span className="text-slate-500 block text-[10px]">MAC Address</span>
                  <span dir="ltr" className="font-mono text-cyan-300">{item.mac_address || '—'}</span>
                </div>
                <div>
                  <span className="text-slate-500 block text-[10px]">IP Address</span>
                  <span dir="ltr" className="font-mono text-slate-200">{item.address || '—'}</span>
                </div>
              </div>

              <div className="grid grid-cols-3 gap-2">
                <button
                  onClick={() => handleAction(item, item.disabled ? 'enable' : 'disable')}
                  disabled={busy}
                  className="flex items-center justify-center gap-1 py-2 px-2 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 text-[11px] font-semibold"
                >
                  {item.disabled ? <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" /> : <Ban className="w-3.5 h-3.5 text-amber-400" />}
                  <span>{item.disabled ? 'تفعيل' : 'إيقاف'}</span>
                </button>
                <button
                  onClick={() => {
                    setEditItem(item)
                    setEditComment(item.comment)
                    setEditType(item.type)
                  }}
                  disabled={busy}
                  className="flex items-center justify-center gap-1 py-2 px-2 rounded-xl bg-cyan-950/60 hover:bg-cyan-900/70 border border-cyan-800/60 text-cyan-300 text-[11px] font-semibold"
                >
                  <Edit3 className="w-3.5 h-3.5" />
                  <span>تعديل</span>
                </button>
                <button
                  onClick={() => handleAction(item, 'remove')}
                  disabled={busy}
                  className="flex items-center justify-center gap-1 py-2 px-2 rounded-xl bg-rose-950/60 hover:bg-rose-900/70 border border-rose-800/60 text-rose-300 text-[11px] font-semibold"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                  <span>حذف</span>
                </button>
              </div>
            </div>
          ))
        ) : (
          <div className="p-8 text-center text-slate-500 text-xs">
            {loading ? 'جاري تحميل قائمة IP Binding...' : 'لا توجد عناصر IP Binding مسجلة.'}
          </div>
        )}
      </div>

      {/* Desktop Table */}
      <div className="hidden md:block overflow-x-auto">
        <table className="w-full text-right text-xs">
          <thead className="bg-slate-950/70 text-slate-400 border-b border-slate-800 font-medium">
            <tr>
              <th className="p-3.5">اسم المشترك (Comment)</th>
              <th className="p-3.5">الراوتر</th>
              <th className="p-3.5">عنوان MAC</th>
              <th className="p-3.5">عنوان IP</th>
              <th className="p-3.5">النوع</th>
              <th className="p-3.5">الحالة</th>
              <th className="p-3.5 text-center">إدارة</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/60 text-slate-300">
            {items.length > 0 ? (
              items.map((item) => (
                <tr key={`${item.router_id}:${item.id}`} className="hover:bg-slate-800/30 transition">
                  <td className="p-3.5 font-bold text-slate-100">{item.comment || '—'}</td>
                  <td className="p-3.5">
                    <div className="flex items-center gap-1.5">
                      <Server className="w-3.5 h-3.5 text-slate-400" />
                      <span>{item.router_name}</span>
                    </div>
                  </td>
                  <td className="p-3.5 font-mono text-cyan-300" dir="ltr">{item.mac_address || '—'}</td>
                  <td className="p-3.5 font-mono text-slate-200" dir="ltr">{item.address || '—'}</td>
                  <td className="p-3.5">{typeBadge(item.type)}</td>
                  <td className="p-3.5">
                    {item.disabled ? (
                      <span className="px-2 py-0.5 rounded-full text-[10px] bg-amber-950 text-amber-300 border border-amber-800">
                        معطّل
                      </span>
                    ) : (
                      <span className="px-2 py-0.5 rounded-full text-[10px] bg-emerald-950 text-emerald-300 border border-emerald-800">
                        مفعّل
                      </span>
                    )}
                  </td>
                  <td className="p-3.5 text-center">
                    <div className="flex items-center justify-center gap-1.5">
                      <button
                        onClick={() => handleAction(item, item.disabled ? 'enable' : 'disable')}
                        disabled={busy}
                        title={item.disabled ? 'تفعيل' : 'إيقاف مؤقت'}
                        className="p-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200"
                      >
                        {item.disabled ? <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" /> : <Ban className="w-3.5 h-3.5 text-amber-400" />}
                      </button>
                      <button
                        onClick={() => {
                          setEditItem(item)
                          setEditComment(item.comment)
                          setEditType(item.type)
                        }}
                        disabled={busy}
                        title="تعديل الاسم أو النوع"
                        className="p-1.5 rounded-lg bg-cyan-950/60 hover:bg-cyan-900/70 border border-cyan-800/60 text-cyan-300"
                      >
                        <Edit3 className="w-3.5 h-3.5" />
                      </button>
                      <button
                        onClick={() => handleAction(item, 'remove')}
                        disabled={busy}
                        title="حذف"
                        className="p-1.5 rounded-lg bg-rose-950/60 hover:bg-rose-900/70 border border-rose-800/60 text-rose-300"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </td>
                </tr>
              ))
            ) : (
              <tr>
                <td colSpan={7} className="p-8 text-center text-slate-500">
                  {loading ? 'جاري تحميل قائمة IP Binding...' : 'لا توجد عناصر IP Binding مسجلة.'}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {/* Add Modal */}
      {showAdd && (
        <div className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-end sm:items-center justify-center p-4">
          <form
            onSubmit={handleAdd}
            className="bg-slate-900 border border-slate-700 rounded-2xl max-w-md w-full p-5 space-y-3.5 shadow-2xl"
          >
            <div className="flex items-center justify-between">
              <h4 className="text-sm font-bold text-slate-100">إضافة مشترك إلى IP Binding</h4>
              <button type="button" onClick={() => setShowAdd(false)} className="p-1 text-slate-400 hover:text-white">
                <X className="w-4 h-4" />
              </button>
            </div>

            <div>
              <label className="block text-[11px] text-slate-400 mb-1">الراوتر</label>
              <select
                value={newRouterId}
                onChange={(e) => setNewRouterId(e.target.value)}
                className="w-full bg-slate-950 border border-slate-700 rounded-xl px-3 py-2 text-xs text-slate-100"
              >
                {apiRouters.map((r) => (
                  <option key={r.id} value={r.id}>{r.name}</option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-[11px] text-slate-400 mb-1">اسم المشترك (Comment)</label>
              <input
                type="text"
                value={newComment}
                onChange={(e) => setNewComment(e.target.value)}
                placeholder="مثال: محل أبو علي / كاميرات"
                className="w-full bg-slate-950 border border-slate-700 rounded-xl px-3 py-2 text-xs text-slate-100"
              />
            </div>

            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block text-[11px] text-slate-400 mb-1">MAC Address</label>
                <input
                  type="text"
                  dir="ltr"
                  value={newMac}
                  onChange={(e) => setNewMac(e.target.value)}
                  placeholder="AA:BB:CC:DD:EE:FF"
                  className="w-full bg-slate-950 border border-slate-700 rounded-xl px-3 py-2 text-xs font-mono text-slate-100"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-400 mb-1">IP Address (اختياري)</label>
                <input
                  type="text"
                  dir="ltr"
                  value={newAddress}
                  onChange={(e) => setNewAddress(e.target.value)}
                  placeholder="10.0.0.50"
                  className="w-full bg-slate-950 border border-slate-700 rounded-xl px-3 py-2 text-xs font-mono text-slate-100"
                />
              </div>
            </div>

            <div>
              <label className="block text-[11px] text-slate-400 mb-1">النوع (Type)</label>
              <select
                value={newType}
                onChange={(e) => setNewType(e.target.value as any)}
                className="w-full bg-slate-950 border border-slate-700 rounded-xl px-3 py-2 text-xs text-slate-100"
              >
                <option value="bypassed">مستثنى (Bypassed)</option>
                <option value="regular">عادي (Regular)</option>
                <option value="blocked">محظور (Blocked)</option>
              </select>
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setShowAdd(false)}
                className="px-4 py-2 rounded-xl bg-slate-800 text-slate-300 text-xs"
              >
                إلغاء
              </button>
              <button
                type="submit"
                disabled={busy}
                className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold"
              >
                {busy ? 'جاري الحفظ...' : 'إضافة وحفظ'}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Edit Modal */}
      {editItem && (
        <div className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-end sm:items-center justify-center p-4">
          <form
            onSubmit={handleSaveEdit}
            className="bg-slate-900 border border-slate-700 rounded-2xl max-w-md w-full p-5 space-y-3.5 shadow-2xl"
          >
            <div className="flex items-center justify-between">
              <h4 className="text-sm font-bold text-slate-100">تعديل مشترك IP Binding</h4>
              <button type="button" onClick={() => setEditItem(null)} className="p-1 text-slate-400 hover:text-white">
                <X className="w-4 h-4" />
              </button>
            </div>

            <div>
              <label className="block text-[11px] text-slate-400 mb-1">اسم المشترك (Comment)</label>
              <input
                type="text"
                value={editComment}
                onChange={(e) => setEditComment(e.target.value)}
                className="w-full bg-slate-950 border border-slate-700 rounded-xl px-3 py-2 text-xs text-slate-100"
              />
            </div>

            <div>
              <label className="block text-[11px] text-slate-400 mb-1">النوع</label>
              <select
                value={editType}
                onChange={(e) => setEditType(e.target.value as any)}
                className="w-full bg-slate-950 border border-slate-700 rounded-xl px-3 py-2 text-xs text-slate-100"
              >
                <option value="bypassed">مستثنى (Bypassed)</option>
                <option value="regular">عادي (Regular)</option>
                <option value="blocked">محظور (Blocked)</option>
              </select>
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setEditItem(null)} className="px-4 py-2 rounded-xl bg-slate-800 text-slate-300 text-xs">
                إلغاء
              </button>
              <button type="submit" disabled={busy} className="px-4 py-2 rounded-xl bg-cyan-600 hover:bg-cyan-500 text-white text-xs font-bold">
                {busy ? 'جاري الحفظ...' : 'حفظ التعديلات'}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  )
}
