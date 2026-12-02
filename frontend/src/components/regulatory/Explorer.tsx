import type { KeyboardEvent } from 'react'
import { ChevronRight, Folder, FolderOpen, Home, Trash2 } from 'lucide-react'

import { ErpButton, ErpDataTable, ErpEmptyState, ErpPanel, ErpStatusBadge, ErpToolbar } from '../erp'
import { authorityLabels, folderPath, type CaseEntry, type DisplayNames } from './regulatory'
import type { DeleteItem } from './DeleteFolder'
import { RenameButton, type StartRename } from './Rename'

function renameShortcut(event: KeyboardEvent, start?: () => void) {
  if (event.key === 'F2' && start) {
    event.preventDefault()
    start()
  }
}

export function FolderTrail({ company, path, names, navigate, current }: {
  company: string; path: string[]; names: DisplayNames; navigate: (path: string[]) => void; current?: string
}) {
  const labels = [company, ...path.map((_, i) => names.folder(path.slice(0, i + 1)))]
  if (current) labels.push(current)
  return <nav aria-label="Ruta de carpetas" className="regulatory-path">
    <ol>{labels.map((label, i) => <li key={i}>
      {i > 0 && <ChevronRight size={14} aria-hidden="true" />}
      {i === labels.length - 1 ? <strong aria-current="page">{i === 0 && <Home size={16} aria-hidden="true" />}{label}</strong>
        : <button type="button" onClick={() => navigate(path.slice(0, i))}>{i === 0 && <Home size={16} aria-hidden="true" />}{label}</button>}
    </li>)}</ol>
  </nav>
}

type Props = {
  rows: CaseEntry[]; names: DisplayNames; path: string[]; navigate: (value: string[]) => void
  search: string; setSearch: (value: string) => void; status: string; setStatus: (value: string) => void
  open: (id: string) => void; rename?: StartRename; remove?: (item: DeleteItem) => void
}

export function Explorer({ rows, names, path, navigate, open, rename, remove, search, setSearch, status, setStatus }: Props) {
  const term = search.trim().toLocaleLowerCase('es')
  const filtered = Boolean(term || status)
  const folders = new Map<string, number>()
  const items: CaseEntry[] = []
  if (!path.length) Object.keys(authorityLabels).forEach(authority => folders.set(authority, 0))
  for (const row of rows) {
    const parts = folderPath(row)
    if (!path.every((key, i) => key === parts[i])) continue
    const next = parts[path.length]
    if (next) folders.set(next, (folders.get(next) ?? 0) + 1)
    if (!filtered && next) continue
    if (status && status !== row.status) continue
    const terms = [...parts, ...parts.map((_, i) => names.folder(parts.slice(0, i + 1))), names.case(row), row.periodLabel]
    if (!term || terms.join(' ').toLocaleLowerCase('es').includes(term)) items.push(row)
  }
  const tiles = [...folders.keys()].map(key => {
    const child = [...path, key]
    return { key, child, name: names.folder(child), count: folders.get(key) ?? 0 }
  }).filter(tile => !status && (!term || tile.name.toLocaleLowerCase('es').includes(term)))
    .sort((a, b) => a.name.localeCompare(b.name, 'es'))
  return <>
    <ErpToolbar>
      <label className="search-field">Buscar expediente<input type="search" value={search}
        placeholder="Nombre, trámite o período" onChange={event => setSearch(event.target.value)} /></label>
      <label className="search-field">Estado<select value={status} onChange={event => setStatus(event.target.value)}>
        <option value="">Todos</option><option value="PENDING">Pendiente</option><option value="FILED">Presentado</option>
      </select></label>
    </ErpToolbar>
    {tiles.length > 0 && <ErpPanel title="Carpetas" className="regulatory-folder-panel">
      <ul className="regulatory-folders">{tiles.map(({ key, child, name, count }) => {
        const change = rename && (() => rename({ target: { kind: 'folder', path: child }, current: name }))
        return <li key={key} className="regulatory-folder-tile" data-authority={child[0]}>
          <button type="button" className="regulatory-open-folder" aria-label={name} onClick={() => navigate(child)}
            onKeyDown={event => renameShortcut(event, change)}>
            <span className="regulatory-folder-graphic" aria-hidden="true"><i /></span>
            <span className="regulatory-tile-name">{name}</span>
            <span className="regulatory-tile-count">{count} {count === 1 ? 'expediente' : 'expedientes'}</span>
          </button>
          {change && <RenameButton name={name} onClick={change} />}
          {remove && child.length > 1 && <ErpButton variant="icon" className="regulatory-delete-button" aria-label={'Borrar carpeta ' + name} onClick={() => remove({ target: { kind: 'folder', path: child }, name, count, pathLabel: child.map((_, i) => names.folder(child.slice(0, i + 1))).join(' / '), parentPath: path })}><Trash2 size={16} aria-hidden="true" /></ErpButton>}
        </li>
      })}</ul>
    </ErpPanel>}
    {(items.length > 0 || !tiles.length) && <ErpPanel title={filtered ? 'Resultados' : 'Expedientes'}>
      <ErpDataTable ariaLabel="Expedientes regulatorios" rows={items} rowKey={r => r.id}
        columns={[
          { header: 'Nombre', cell: row => <span className="regulatory-entry-name"><Folder aria-hidden="true" size={22} />
            <ErpButton variant="ghost" onClick={() => open(row.id)} onKeyDown={event => renameShortcut(event, rename &&
              (() => rename({ target: { kind: 'case', id: row.id }, current: names.case(row) })))}>{names.case(row)}</ErpButton></span> },
          { header: 'Organismo', cell: row => [authorityLabels[row.authority], row.jurisdiction].filter(Boolean).join(' · ') },
          { header: 'Período', cell: row => row.periodLabel + ' · ' + row.year },
          { header: 'Estado', cell: row => <ErpStatusBadge tone={row.status === 'FILED' ? 'success' : 'warning'}>{row.status === 'FILED' ? 'Presentado' : 'Pendiente'}</ErpStatusBadge> },
          ...(remove ? [{ header: 'Borrar', cell: (row: CaseEntry) => <ErpButton variant="icon" aria-label={'Borrar expediente ' + names.case(row)} onClick={() => remove({ target: { kind: 'case', id: row.id }, name: names.case(row), count: 1, pathLabel: [...folderPath(row).map((_, i) => names.folder(folderPath(row).slice(0, i + 1))), names.case(row)].join(' / '), parentPath: folderPath(row) })}><Trash2 size={16} aria-hidden="true" /></ErpButton> }] : []),
          ...(rename ? [{ header: 'Acciones', cell: (row: CaseEntry) => <RenameButton name={names.case(row)}
            onClick={() => rename({ target: { kind: 'case', id: row.id }, current: names.case(row) })} /> }] : []),
        ]}
        emptyState={<div className="regulatory-empty"><FolderOpen size={34} aria-hidden="true" />
          <ErpEmptyState title={filtered ? 'Sin resultados' : 'Carpeta vacía'} description={filtered ? 'Prueba con otro nombre o estado.' : 'Todavía no hay expedientes en esta carpeta.'} /></div>} />
    </ErpPanel>}
  </>
}
