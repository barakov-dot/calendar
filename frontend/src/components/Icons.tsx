import type { ReactNode } from 'react'

function Icon({ children, className = 'size-6' }: { children: ReactNode; className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={className}
    >
      {children}
    </svg>
  )
}

type Props = { className?: string }

export const CalendarIcon = (props: Props) => (
  <Icon {...props}>
    <rect x="3.5" y="5" width="17" height="15.5" rx="2.5" />
    <path d="M3.5 9.5h17M8 3v4M16 3v4M8 13.5h.01M12 13.5h.01M16 13.5h.01M8 17h.01M12 17h.01" />
  </Icon>
)
export const CheckSquareIcon = (props: Props) => (
  <Icon {...props}>
    <rect x="3.5" y="3.5" width="17" height="17" rx="4" />
    <path d="m8 12.5 3 3 5-6" />
  </Icon>
)
export const BuildingIcon = (props: Props) => (
  <Icon {...props}>
    <path d="M4 20.5V5a1.5 1.5 0 0 1 1.5-1.5h7A1.5 1.5 0 0 1 14 5v15.5M14 9.5h4.5A1.5 1.5 0 0 1 20 11v9.5M2.5 20.5h19M8 8h2M8 12h2M8 16h2M17 13.5h.01M17 17h.01" />
  </Icon>
)
export const GearIcon = (props: Props) => (
  <Icon {...props}>
    <circle cx="12" cy="12" r="3" />
    <path d="M19.4 15a1.7 1.7 0 0 0 .34 1.87l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.7 1.7 0 0 0-1.87-.34 1.7 1.7 0 0 0-1.04 1.56V21a2 2 0 1 1-4 0v-.09a1.7 1.7 0 0 0-1.11-1.56 1.7 1.7 0 0 0-1.87.34l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.7 1.7 0 0 0 .34-1.87 1.7 1.7 0 0 0-1.56-1.04H3a2 2 0 1 1 0-4h.09a1.7 1.7 0 0 0 1.56-1.11 1.7 1.7 0 0 0-.34-1.87l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.7 1.7 0 0 0 1.87.34H9a1.7 1.7 0 0 0 1.04-1.56V3a2 2 0 1 1 4 0v.09a1.7 1.7 0 0 0 1.04 1.56 1.7 1.7 0 0 0 1.87-.34l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.7 1.7 0 0 0-.34 1.87V9a1.7 1.7 0 0 0 1.56 1.04H21a2 2 0 1 1 0 4h-.09a1.7 1.7 0 0 0-1.51.96Z" />
  </Icon>
)
export const BellIcon = (props: Props) => (
  <Icon {...props}>
    <path d="M6 9a6 6 0 1 1 12 0c0 6 2.5 7 2.5 7h-17S6 15 6 9ZM10 19.5a2 2 0 0 0 4 0" />
  </Icon>
)
export const ReportIcon = (props: Props) => (
  <Icon {...props}>
    <path d="M6 3.5h8l4.5 4.5v12.5H6zM14 3.5V8h4.5M9 12.5h6M9 16h6" />
  </Icon>
)
export const UploadIcon = (props: Props) => (
  <Icon {...props}>
    <path d="M12 15V4m0 0L7.5 8.5M12 4l4.5 4.5M4.5 15v5h15v-5" />
  </Icon>
)
export const InboxIcon = (props: Props) => (
  <Icon {...props}>
    <path d="M3.5 13.5 6 5h12l2.5 8.5v5.5h-17zM3.5 13.5H9a3 3 0 0 0 6 0h5.5" />
  </Icon>
)
export const DemandIcon = (props: Props) => (
  <Icon {...props}>
    <path d="M6 3.5h8l4.5 4.5v12.5H6zM14 3.5V8h4.5M12.2 11v4M12.2 17.8h.01" />
  </Icon>
)
export const KeyIcon = (props: Props) => (
  <Icon {...props}>
    <path d="M14.5 14.5a5.5 5.5 0 1 0-5.2-3.7L3.5 16.6v3.9h3.9v-2.4h2.4v-2.4h1.9l1.1-1.1c.5.2 1.1.1 1.7.1zM16 8h.01" />
  </Icon>
)
export const LockIcon = (props: Props) => (
  <Icon {...props}>
    <rect x="5" y="10.5" width="14" height="10" rx="2.5" />
    <path d="M8 10.5V8a4 4 0 0 1 8 0v2.5" />
  </Icon>
)
export const MessageIcon = (props: Props) => (
  <Icon {...props}>
    <path d="M4 5.5h16v11H9.5L4 20z" />
  </Icon>
)
export const ListIcon = (props: Props) => (
  <Icon {...props}>
    <path d="M9 6.5h11M9 12h11M9 17.5h11M4.5 6.5h.01M4.5 12h.01M4.5 17.5h.01" />
  </Icon>
)
export const GridIcon = (props: Props) => (
  <Icon {...props}>
    <rect x="3.5" y="4" width="17" height="16" rx="2.5" />
    <path d="M3.5 9.5h17M3.5 15h17M9.5 4v16" />
  </Icon>
)
export const PencilIcon = (props: Props) => (
  <Icon {...props}>
    <path d="M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16zM13.5 6.5l4 4" />
  </Icon>
)
export const HistoryIcon = (props: Props) => (
  <Icon {...props}>
    <circle cx="12" cy="12" r="8.5" />
    <path d="M12 7.5V12l3 2" />
  </Icon>
)
export const PlusIcon = (props: Props) => (
  <Icon {...props}>
    <path d="M12 5v14M5 12h14" />
  </Icon>
)
export const ChevronIcon = (props: Props) => (
  <Icon {...props}>
    <path d="m9 6 6 6-6 6" />
  </Icon>
)
export const UsersIcon = (props: Props) => (
  <Icon {...props}>
    <circle cx="9" cy="8" r="3.5" />
    <path d="M2.5 20a6.5 6.5 0 0 1 13 0M16 4.8a3.5 3.5 0 0 1 0 6.4M18 14.3a6.5 6.5 0 0 1 3.5 5.7" />
  </Icon>
)
export const SendIcon = (props: Props) => (
  <Icon {...props}>
    <path d="M21 3 3 10.5l7 3 3 7zM10 13.5 21 3" />
  </Icon>
)
