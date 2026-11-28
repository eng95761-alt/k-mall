import React, { useState, useEffect, useCallback } from 'react'
import { Header } from './components/Header'
import { StatsCards } from './components/StatsCards'
import { MonitoringTab } from './components/tabs/MonitoringTab'
import { NetworkTab } from './components/tabs/NetworkTab'
import { VoucherStudioTab } from './components/tabs/VoucherStudioTab'
import { CleanupMaintenanceTab } from './components/tabs/CleanupMaintenanceTab'
import { CommercialTab } from './components/tabs/CommercialTab'
import { SecurityAuditTab } from './components/tabs/SecurityAuditTab'
import { LoginModal } from './components/LoginModal'
import { Activity, Layers, Ticket, Trash2, Users, ShieldCheck } from 'lucide-react'
import { SystemOverview, AlertItem } from './types'
import { api } from './api'

export const App: React.FC = () => {
  const [overview, setOverview] = useState<SystemOverview | null>(null)
  const [alerts, setAlerts] = useState<AlertItem[]>([])
  const [activeTab, setActiveTab] = useState<string>('monitoring')
  const [selectedRouterId, setSelectedRouterId] = useState<string | null>(null)
  const [isLoggedIn, setIsLoggedIn] = useState<boolean>(true)
  const [refreshCountdown, setRefreshCountdown] = useState<number>(15)
  const [isRefreshing, setIsRefreshing] = useState<boolean>(false)
  const [refreshTick, setRefreshTick] = useState<number>(0)

  const fetchData = useCallback(async (manual = false) => {
    if (manual) {
      setIsRefreshing(true)
      await Promise.race([
        api.liveSync().catch(() => {}),
        new Promise((resolve) => setTimeout(resolve, 9000)),
      ])
    }
    try {
      const [ovData, alData] = await Promise.all([
        api.getOverview(),
        api.getAlerts().catch(() => []),
      ])
      setOverview(ovData)
      const activeAlerts = (alData || []).filter((a: any) => !a.closed_at)
      setAlerts(activeAlerts)
      setIsLoggedIn(true)
      setRefreshTick((t) => t + 1)
    } catch (err: any) {
      if (
        err.message &&
        (err.message.includes('401') ||
          err.message.includes('تسجيل الدخول') ||
          err.message.includes('الجلسة') ||
          err.message.includes('Unauthorized'))
      ) {
        setIsLoggedIn(false)
      }
    } finally {
      if (manual) setIsRefreshing(false)
      setRefreshCountdown(15)
    }
  }, [])

  // Initial fetch
  useEffect(() => {
    fetchData()
  }, [fetchData])

  // Countdown timer for automatic live refresh
  useEffect(() => {
    if (!isLoggedIn) return
    const timer = setInterval(() => {
      setRefreshCountdown((prev) => {
        if (prev <= 1) {
          fetchData()
          return 15
        }
        return prev - 1
      })
    }, 1000)
    return () => clearInterval(timer)
  }, [fetchData, isLoggedIn])

  const handleLogout = async () => {
    try {
      await api.logout()
    } finally {
      setIsLoggedIn(false)
      setOverview(null)
    }
  }

  const handleSelectRouter = (routerId: string) => {
    setSelectedRouterId(routerId)
    setActiveTab('network')
  }

  if (!isLoggedIn) {
    return <LoginModal onLoginSuccess={() => fetchData(true)} />
  }

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col font-['Cairo']">
      <Header
        user={overview?.user ?? null}
        activeTab={activeTab}
        setActiveTab={setActiveTab}
        onRefresh={() => fetchData(true)}
        onLogout={handleLogout}
        refreshCountdown={refreshCountdown}
        isRefreshing={isRefreshing}
        allowWrites={overview?.allow_router_writes ?? false}
      />

      <main className="flex-1 max-w-7xl mx-auto w-full px-3 sm:px-6 lg:px-8 py-4 sm:py-6 pb-24 md:pb-6">
        <StatsCards overview={overview} />

        {activeTab === 'monitoring' && (
          <MonitoringTab
            routers={overview?.routers ?? []}
            alerts={alerts}
            refreshTick={refreshTick}
            onSelectRouter={handleSelectRouter}
            onRefresh={() => fetchData(true)}
          />
        )}

        {activeTab === 'network' && (
          <NetworkTab
            routers={overview?.routers ?? []}
            selectedRouterId={selectedRouterId}
            onSelectRouter={(id) => setSelectedRouterId(id)}
          />
        )}

        {activeTab === 'vouchers' && (
          <VoucherStudioTab
            routers={overview?.routers ?? []}
            allowWrites={overview?.allow_router_writes ?? false}
          />
        )}

        {activeTab === 'cleanup' && (
          <CleanupMaintenanceTab
            routers={overview?.routers ?? []}
            allowWrites={overview?.allow_router_writes ?? false}
          />
        )}

        {activeTab === 'commercial' && <CommercialTab />}

        {activeTab === 'security' && (
          <SecurityAuditTab allowWrites={overview?.allow_router_writes ?? false} />
        )}
      </main>

      {/* Mobile Bottom Navigation Bar */}
      <nav className="md:hidden fixed bottom-0 inset-x-0 z-40 bg-slate-900/95 backdrop-blur-lg border-t border-slate-800 px-1 py-1.5 flex items-center justify-around shadow-2xl">
        {[
          { id: 'monitoring', label: 'الرئيسية', icon: Activity },
          { id: 'network', label: 'الشبكة', icon: Layers },
          { id: 'vouchers', label: 'الكروت', icon: Ticket },
          { id: 'commercial', label: 'المشتركين', icon: Users },
          { id: 'cleanup', label: 'الصيانة', icon: Trash2 },
          { id: 'security', label: 'الأمان', icon: ShieldCheck },
        ].map((item) => {
          const Icon = item.icon
          const active = activeTab === item.id
          return (
            <button
              key={item.id}
              onClick={() => setActiveTab(item.id)}
              className={`flex flex-col items-center justify-center gap-0.5 px-2 py-1 rounded-xl text-[10px] font-medium transition ${
                active ? 'text-cyan-400 bg-cyan-950/50' : 'text-slate-400'
              }`}
            >
              <Icon className={`w-4 h-4 ${active ? 'text-cyan-400' : 'text-slate-500'}`} />
              <span>{item.label}</span>
            </button>
          )
        })}
      </nav>
    </div>
  )
}

export default App
