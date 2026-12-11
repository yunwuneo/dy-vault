import { Link } from 'react-router-dom'
import { Avatar } from '../ui'
import { creatorHref } from './creatorStatus'

export function CreatorChip({ id, name, avatar, local, count }: {
  id: number; name: string; avatar?: string | null; local?: boolean; count?: number
}) {
  return <Link className="creator-chip" to={creatorHref(id)}>
    <Avatar url={avatar} name={name} size={20} /><span>{name}</span>
    {local && <small>本地</small>}{count !== undefined && <small>{count} 件</small>}
  </Link>
}
