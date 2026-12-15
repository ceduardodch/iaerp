import {
  Bell, BriefcaseBusiness, Building2, ChartNoAxesCombined, ChevronDown, CircleAlert,
  ClipboardList, ContactRound, FileSignature, Files, FolderOpen, Landmark, LayoutDashboard,
  LogOut, Menu, Package, PanelLeft, ReceiptText, Search, Settings, ShoppingBag, Users, Wallet,
} from 'lucide-react'
import type { Party } from '../api'
import './WorkspaceNavigation.css'
import { useEffect, useRef, useState } from 'react'

import { useAuth } from '../auth'
import { ErpModal } from './erp/ErpModal'

export type Section = 'overview' | 'parties' | 'catalogs' | 'invoices' | 'purchases' | 'receivables' | 'organization' | 'contracts' | 'crm' | 'tax' | 'regulatory' | 'action-queue' | 'payroll' | 'notifications' | 'errors'

type NavigationItem = { id: Section; label: string }
type NavigationGroup = { id: string; label: string; items: NavigationItem[] }

const overviewItem: NavigationItem = { id: 'overview', label: 'Resumen' }

const navigationGroups: NavigationGroup[] = [
  {
    id: 'commercial',
    label: 'Comercial',
    items: [
      { id: 'action-queue', label: 'Bandeja de acción' },
      { id: 'crm', label: 'CRM' },
      { id: 'parties', label: 'Contactos' },
      { id: 'contracts', label: 'Contratos' },
    ],
  },
  {
    id: 'operations',
    label: 'Operaciones',
    items: [
      { id: 'invoices', label: 'Facturas' },
      { id: 'receivables', label: 'Cartera' },
      { id: 'purchases', label: 'Compras' },
      { id: 'tax', label: 'Tributario' },
      { id: 'regulatory', label: 'Expedientes regulatorios' },
    ],
  },
  {
    id: 'administration',
    label: 'Administración',
    items: [
      { id: 'catalogs', label: 'Catálogos' },
      { id: 'organization', label: 'Empresa' },
      { id: 'payroll', label: 'Nómina' },
      { id: 'notifications', label: 'Avisos' },
      { id: 'errors', label: 'Errores' },
    ],
  },
]

const allItems = [overviewItem, ...navigationGroups.flatMap((group) => group.items)]

const sectionIcons = {
  overview: LayoutDashboard, parties: ContactRound, catalogs: Package, invoices: ReceiptText,
  purchases: ShoppingBag, receivables: Wallet, organization: Building2, contracts: FileSignature,
  crm: ChartNoAxesCombined, tax: Landmark, regulatory: FolderOpen, 'action-queue': ClipboardList,
  payroll: Users, notifications: Bell, errors: CircleAlert,
}
const groupIcons: Record<string, typeof BriefcaseBusiness> = {
  commercial: BriefcaseBusiness, operations: Files, administration: Settings,
}

function normalized(value: string) {
  return value.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase('es')
}

function NavigationButton({
  item,
  currentSection,
  onSelect,
}: {
  item: NavigationItem
  currentSection: Section
  onSelect: (section: Section) => void
}) {
  const Icon = sectionIcons[item.id]
  const active = currentSection === item.id
  return (
    <button
      type="button"
      className={active ? 'active' : ''}
      title={item.label}
      aria-current={active ? 'page' : undefined}
      onClick={() => onSelect(item.id)}
    >
      <Icon size={18} aria-hidden="true" />
      {item.label}
    </button>
  )
}

export function Sidebar({
  currentSection,
  onNavigate,
  organizationName,
  ruc,
  parties,
  onFindParty,
}: {
  currentSection: Section
  onNavigate: (section: Section) => void
  organizationName: string
  ruc: string
  parties: Party[]
  onFindParty: (party: Party) => void
}) {
  const auth = useAuth()
  const groupTriggerRefs = useRef<Record<string, HTMLButtonElement | null>>({})
  const [openGroup, setOpenGroup] = useState<string | null>(null)
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false)
  const [collapsed, setCollapsed] = useState(false)
  const [searchOpen, setSearchOpen] = useState(false)
  const [query, setQuery] = useState('')
  const term = normalized(query.trim())
  const matches = allItems.filter(item => normalized(item.label).includes(term))
  const contacts = term ? parties.filter(party =>
    normalized(party.name + ' ' + party.identificationNumber).includes(term),
  ).slice(0, 8) : []
  const currentItem = allItems.find((item) => item.id === currentSection) ?? overviewItem

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        if (document.querySelector('[role="dialog"]')) return
        event.preventDefault()
        setQuery('')
        setSearchOpen(true)
        return
      }
      if (document.querySelector('[role="dialog"]')) return
      if (event.key !== 'Escape' || !openGroup) return
      event.preventDefault()
      const trigger = groupTriggerRefs.current[openGroup]
      setOpenGroup(null)
      window.requestAnimationFrame(() => trigger?.focus())
    }

    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('keydown', onKey)
    }
  }, [openGroup])

  function selectSection(section: Section) {
    setSearchOpen(false)
    setMobileMenuOpen(false)
    onNavigate(section)
  }

  return (
    <header className={collapsed ? 'app-header rail-compact' : 'app-header'}>
      <div className="app-header-inner">
        <div className="workspace-brand">
          <strong className="app-brand"><span className="workspace-mark" aria-hidden="true"><i /><i /><i /></span>IAERP</strong>
          <button type="button" className="workspace-toggle" aria-label={collapsed ? 'Ampliar navegación' : 'Contraer navegación'}
            aria-expanded={!collapsed} onClick={() => setCollapsed(!collapsed)}><PanelLeft size={18} aria-hidden="true" /></button>
        </div>
        <span className="app-current-section" aria-hidden="true">{currentItem.label}</span>

        <nav className="app-nav" aria-label="Navegación principal">
          <NavigationButton item={overviewItem} currentSection={currentSection} onSelect={selectSection} />
          {navigationGroups.map((group) => {
            const Icon = groupIcons[group.id]!
            const groupActive = group.items.some((item) => item.id === currentSection)
            const expanded = !collapsed && openGroup === group.id
            return (
              <div className="app-nav-group" key={group.id}>
                <button
                  ref={(element) => { groupTriggerRefs.current[group.id] = element }}
                  type="button"
                  className={groupActive ? 'group-active' : ''}
                  aria-expanded={expanded}
                  aria-controls={expanded ? `nav-group-${group.id}` : undefined}
                  title={group.label}
                  onClick={() => {
                    setCollapsed(false)
                    setOpenGroup(expanded ? null : group.id)
                  }}
                >
                  <Icon aria-hidden="true" size={18} />
                  {group.label}
                  <ChevronDown aria-hidden="true" size={16} />
                </button>
                {expanded ? (
                  <div id={`nav-group-${group.id}`} className="app-nav-group-menu" aria-label={group.label}>
                    {group.items.map((item) => (
                      <NavigationButton key={item.id} item={item} currentSection={currentSection} onSelect={selectSection} />
                    ))}
                  </div>
                ) : null}
              </div>
            )
          })}
        </nav>

        <button type="button" className="workspace-search" aria-label="Buscar módulos o contactos"
          aria-keyshortcuts="Control+k Meta+k" onClick={() => { setQuery(''); setSearchOpen(true) }}>
          <Search size={18} aria-hidden="true" /><span>Buscar módulos o contactos</span><kbd>⌘ K</kbd>
        </button>
        <div className="workspace-mobile-company"><strong>{organizationName}</strong>RUC {ruc}</div>
        <div className="app-session">
          <Building2 aria-hidden="true" size={17} />
          <span title={auth.displayName}>{organizationName} · RUC {ruc}</span>
          <button type="button" onClick={() => void auth.logout()}><LogOut aria-hidden="true" size={17} />Cerrar sesión</button>
        </div>

        <button
          type="button"
          className="app-menu-button"
          aria-haspopup="dialog"
          aria-expanded={mobileMenuOpen}
          onClick={() => setMobileMenuOpen(true)}
        >
          <Menu aria-hidden="true" size={20} />
          Menú
        </button>
      </div>

      {searchOpen && (
        <ErpModal title="Buscar en IAERP" initialFocusSelector="#workspace-query" onClose={() => setSearchOpen(false)}>
          <div className="workspace-results">
            <input id="workspace-query" aria-label="Buscar módulo, contacto o identificación" type="search"
              placeholder="Módulo, contacto o identificación" value={query}
              onChange={event => setQuery(event.target.value)}
              onKeyDown={event => {
                if (event.key !== 'Enter' || event.nativeEvent.isComposing) return
                if (matches[0]) selectSection(matches[0].id)
                else if (contacts[0]) {
                  setSearchOpen(false)
                  onFindParty(contacts[0])
                }
              }} />
            {matches.map(item => <NavigationButton key={item.id} item={item} currentSection={currentSection} onSelect={selectSection} />)}
            {contacts.map(party => (
              <button key={party.id} type="button" onClick={() => { setSearchOpen(false); onFindParty(party) }}>
                <ContactRound size={18} aria-hidden="true" />
                <span>{party.name}<small>{party.identificationNumber}</small></span>
              </button>
            ))}
            {!contacts.length && !matches.length && <p role="status">Sin resultados. Prueba con otro nombre o identificación.</p>}
          </div>
        </ErpModal>
      )}
      {mobileMenuOpen ? (
        <ErpModal title="Menú principal" onClose={() => setMobileMenuOpen(false)} variant="drawer" closeLabel="Cerrar menú">
          <nav className="mobile-navigation" aria-label="Navegación principal móvil">
            <section aria-labelledby="mobile-nav-overview">
              <h3 id="mobile-nav-overview">Inicio</h3>
              <NavigationButton item={overviewItem} currentSection={currentSection} onSelect={selectSection} />
            </section>
            {navigationGroups.map((group) => (
              <section key={group.id} aria-labelledby={`mobile-nav-${group.id}`}>
                <h3 id={`mobile-nav-${group.id}`}>{group.label}</h3>
                {group.items.map((item) => (
                  <NavigationButton key={item.id} item={item} currentSection={currentSection} onSelect={selectSection} />
                ))}
              </section>
            ))}
          </nav>
          <div className="mobile-navigation-session">
            <strong>{organizationName}</strong>
            <span>RUC {ruc}</span>
            <button type="button" onClick={() => void auth.logout()}>Cerrar sesión</button>
          </div>
        </ErpModal>
      ) : null}
    </header>
  )
}
