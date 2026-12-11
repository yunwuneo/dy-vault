import { Disclosure } from '../../Disclosure'
import { CopyButton } from '../../ui'

export const storagePathExample = '/mnt/hdd1/dy-vault'

const mountExample = `services:
  dy-vault:
    volumes:
      - ${storagePathExample}:${storagePathExample}`

export function DockerMountHint({ title = '看不到我的硬盘？（Docker 挂载说明）', open, onOpenChange }: {
  title?: string; open?: boolean; onOpenChange?: (open: boolean) => void
}) {
  return <Disclosure title={title} variant="ghost" open={open} onOpenChange={onOpenChange} lazy>
    <div className="stack">
      <p>在 <code>docker-compose.yml</code> 的现有卷映射中添加外部存储，然后运行 <code>docker compose up -d</code> 重建容器。</p>
      <div className="storage-code">
        <pre className="json-view">{mountExample}</pre>
        <CopyButton value={mountExample} label="复制 Docker 卷映射" iconOnly />
      </div>
      <p className="muted">左侧是宿主机目录，右侧是容器内路径。宿主机目录需允许容器用户读写。<code>/data</code> 请使用本地文件系统或 Docker 命名卷。</p>
    </div>
  </Disclosure>
}
