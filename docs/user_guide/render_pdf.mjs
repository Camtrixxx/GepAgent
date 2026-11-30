// Render the user guide without contacting the model or the workbench.
import { createRequire } from 'node:module';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { dirname, resolve } from 'node:path';
import { mkdir, writeFile } from 'node:fs/promises';
const require = createRequire(import.meta.url);
const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, '../..');
const { chromium } = require(resolve(root, 'third_party/nanobot/webui/node_modules/playwright'));
const out = resolve(root, 'docs/GEP生态价值助手_使用说明.pdf');
const browser = await chromium.launch({headless:true, args:['--no-sandbox']});
try {
  const page = await browser.newPage({viewport:{width:960,height:1200}});
  await page.goto(pathToFileURL(resolve(here, '使用说明.html')).href);
  await page.emulateMedia({media:'print'});
  await page.evaluate(()=>document.fonts.ready);
  await page.waitForFunction(()=>Array.from(document.images).every(i=>i.complete&&i.naturalWidth>0));
  const layout = await page.locator('.page').evaluateAll(pages=>pages.map((p,i)=>{
    const main=p.querySelector('main').getBoundingClientRect();
    const footer=p.querySelector('footer').getBoundingClientRect();
    return {page:i+1,title:p.dataset.title,contentBottom:main.bottom-p.getBoundingClientRect().top,
      footerTop:footer.top-p.getBoundingClientRect().top,
      overflow:i===0?false:main.bottom>footer.top-8,
      horizontalOverflow:p.scrollWidth>p.clientWidth};
  }));
  const failures=layout.filter(p=>p.overflow||p.horizontalOverflow);
  await mkdir(resolve(root,'logs/manual-20261130'),{recursive:true});
  await writeFile(resolve(root,'logs/manual-20261130/layout.json'),JSON.stringify(layout,null,2));
  if(failures.length)throw new Error(`Content exceeds page: ${JSON.stringify(failures)}`);
  await page.pdf({path:out,preferCSSPageSize:true,printBackground:true,displayHeaderFooter:false,tagged:true,outline:true});
  console.log(JSON.stringify({pdf:out,pages:layout.length,layoutChecks:'passed'}));
} finally {await browser.close();}
