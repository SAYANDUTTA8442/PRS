import { ReactNode, useEffect, useRef, useState } from 'react'

type Item = { id: string; label: string }

type Props = {
  mode: 'passenger' | 'admin'
  signedInAs: string | null
  items: Item[]
  onPassenger: () => void
  onAdmin: () => void
  children: ReactNode
}

export default function Layout({ mode, signedInAs, items, onPassenger, onAdmin, children }: Props) {
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState('')
  const content = useRef<HTMLDivElement>(null)
  const menuButton = useRef<HTMLButtonElement>(null)
  const closeButton = useRef<HTMLButtonElement>(null)
  const ids = items.map(item => item.id).join()

  useEffect(() => {
    const update = () => {
      const list = ids.split(',')
      let current = list[0]
      for (const id of list) {
        const el = document.getElementById(id)
        if (el && el.getBoundingClientRect().top <= 140) current = id
      }
      setActive(current)
    }
    update()
    window.addEventListener('scroll', update, { passive: true })
    return () => window.removeEventListener('scroll', update)
  }, [ids])

  useEffect(() => {
    if (!open) return
    const opener = menuButton.current
    const area = content.current
    area?.setAttribute('inert', '')
    document.body.style.overflow = 'hidden'
    closeButton.current?.focus()
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    const desktop = window.matchMedia('(min-width: 901px)')
    const onResize = () => { if (desktop.matches) setOpen(false) }
    window.addEventListener('keydown', onKey)
    desktop.addEventListener('change', onResize)
    return () => {
      area?.removeAttribute('inert')
      document.body.style.overflow = ''
      window.removeEventListener('keydown', onKey)
      desktop.removeEventListener('change', onResize)
      opener?.focus()
    }
  }, [open])

  function goTo(id: string) {
    setOpen(false)
    setActive(id)
    // wait for the drawer to release the scroll lock
    window.setTimeout(() => document.getElementById(id)?.scrollIntoView({ block: 'start' }), 0)
  }

  function switchTo(go: () => void) {
    setOpen(false)
    go()
    window.scrollTo(0, 0)
  }

  return <div className="shell">
    <aside id="sidebar" className={open ? 'sidebar open' : 'sidebar'}>
      <div className="brand">
        <div className="mark">R</div>
        <div><strong>RAIL-PRS</strong><small>Passenger Reservation System</small></div>
        <button ref={closeButton} className="close-menu" aria-label="Close menu" onClick={() => setOpen(false)}>✕</button>
      </div>
      <nav aria-label="Main">
        <div className="mode-switch">
          <button className={mode === 'passenger' ? 'active' : ''} aria-pressed={mode === 'passenger'} onClick={() => switchTo(onPassenger)}>Passenger</button>
          <button className={mode === 'admin' ? 'active' : ''} aria-pressed={mode === 'admin'} onClick={() => switchTo(onAdmin)}>Admin</button>
        </div>
        <ul className="track">
          {items.map(item => <li key={item.id}>
            <a href={`#${item.id}`} className={active === item.id ? 'current' : ''} aria-current={active === item.id ? 'location' : undefined}
              onClick={e => { e.preventDefault(); goTo(item.id) }}>{item.label}</a>
          </li>)}
        </ul>
      </nav>
      <p className="sidebar-note">Academic prototype, v0.9.6.2</p>
    </aside>
    {open && <div className="backdrop" onClick={() => setOpen(false)} />}
    <div className="content" ref={content}>
      <header className="topbar">
        <button ref={menuButton} className="hamburger" aria-label="Open menu" aria-controls="sidebar" aria-expanded={open} onClick={() => setOpen(true)}><span /><span /><span /></button>
        <strong>{mode === 'passenger' ? 'Passenger services' : 'Operations'}</strong>
        <span className="who">{mode === 'admin' && signedInAs ? signedInAs : 'IST (Asia/Kolkata)'}</span>
      </header>
      <main>{children}</main>
    </div>
  </div>
}
