import Container from '@/components/foundation/Container';
import Section from '@/components/foundation/Section';
import SiteFooter from '@/components/layout/SiteFooter';
import CopyBlock from '@/components/paper/CopyBlock';
import WatermarkWorkbench from '@/components/demo/WatermarkWorkbench';

export default function DemoPage() {
  return <main className="ms-page min-h-screen text-[var(--foreground)]">
    <div id="interactive-demo"><WatermarkWorkbench mode="preset" /></div>
    <Section id="run-locally" tone="blue"><Container>
      <h2 className="text-2xl font-semibold">本地运行预设示例</h2>
      <p className="my-4">需要 Node.js 20.9 或更新版本。启动后打开 /marksec/demo。</p>
      <CopyBlock>{`git clone https://github.com/ZJU-TrustAID/MarkSec.git
cd MarkSec/webpage
npm ci
npm run dev`}</CopyBlock>
    </Container></Section>
    <SiteFooter note="MarkSec 文本水印工作台" />
  </main>;
}
