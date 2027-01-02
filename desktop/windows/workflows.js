import { previewModel } from './view.js';
import { guideDrawings, conceptDrawing } from './guide.js';

const plans = new Map();
const processes = {
  print: '3D printing',
  mill: 'CNC milling',
  lathe: 'Turning',
  router: 'CNC router',
  laser: 'Laser cutting',
  waterjet: 'Waterjet',
  sheet: 'Sheet metal',
  mold: 'Molding',
  supplier: 'Supplier quote',
  bom: 'Assembly BOM',
};
const usd = (cents) =>
  cents == null
    ? 'Needs price'
    : (cents / 100).toLocaleString('en-US', { style: 'currency', currency: 'USD' });
const dollars = (c) => (c == null ? '' : (c / 100).toFixed(2));

export function workflows({
  doc,
  btn,
  el,
  field,
  table,
  chooser,
  row,
  show,
  rpc,
  open,
  draft,
  preview,
  status,
  ask,
  focus,
}) {
  const id = doc.run;
  function section(p, label, expanded = false) {
    const d = el(p, 'details');
    el(d, 'summary', label);
    d.open = expanded;
    return d;
  }
  function list(p, title, items) {
    if (!items?.length) return;
    el(p, 'h4', title);
    const ul = el(p, 'ul');
    for (const text of items) el(ul, 'li', text);
  }
  async function options(p) {
    if (doc.board) return el(p, 'p', 'Open a design project to compare concepts.');
    const review = doc.conceptReview;
    const bar = row(p);
    btn(bar, 'Edit brief', () => show('Brief'));
    btn(
      bar,
      review ? 'Refresh concepts with AI' : 'Compare concepts with AI',
      async () => {
        await ask(
          'concepts',
          'Compare at least two distinct feasible concepts against the current brief. Save a design options review with tradeoffs, manufacturing and tests.',
        );
        await show('Options');
      },
      'accent',
    ).disabled = !doc.brief?.trim();
    if (!doc.brief?.trim()) el(p, 'p', 'Save a brief to compare approaches with AI.');
    const report = el(p, 'div');
    btn(bar, 'Copy comparison', async () => {
      await rpc('copyOptions', { text: report.innerText });
      status('Comparison copied.');
    }).disabled = !review && !doc.options?.length;
    const cards = new Map();
    if (review) {
      el(report, 'h3', review.summary);
      if (doc.reviewStale)
        el(report, 'p', 'The brief has changed. Refresh these concepts before building.');
      const grid = el(report, 'div', null, 'comparison');
      for (const c of review.concepts) {
        const card = el(grid, 'section', null, 'workflow');
        el(card, 'h3', c.name);
        el(card, 'p', c.approach);
        if (c.diagram) {
          const d = c.diagram;
          if (d.view) {
            const image = el(card, 'canvas', null, 'optionDrawing');
            image.setAttribute('aria-label', d.view.caption);
            const pose = conceptDrawing(image, d.view);
            el(card, 'small', 'Concept only · ' + d.view.caption);
            if (d.view.sequence) {
              const slider = el(card, 'input');
              slider.type = 'range';
              slider.value = 0;
              slider.setAttribute('aria-label', 'Concept motion');
              const phase = el(card, 'p');
              slider.oninput = () => {
                const step = d.view.sequence.phases.filter((s) => s.at <= +slider.value).at(-1);
                phase.textContent = step.title + ' · ' + step.action;
                pose(+slider.value);
              };
              slider.oninput();
            }
          }
          el(card, 'b', d.principle);
          el(card, 'p', [d.constraint, d.action, d.test].join(' → '), 'stepCheck');
        }
        el(card, 'p', 'Load path · ' + c.load_path);
        list(card, 'Advantages', c.benefits);
        list(card, 'Tradeoffs', c.tradeoffs);
        list(card, 'Release blockers', c.release_blockers);
        const build = section(card, 'Manufacturing & checks');
        for (const item of c.manufacturing) {
          el(build, 'b', [item.part, item.material, item.process].join(' · '));
          el(build, 'p', item.operations.join(' → '));
          el(build, 'p', item.inspection);
        }
        for (const f of c.failures) {
          el(build, 'b', f.mode + ' · ' + f.consequence);
          el(build, 'p', [f.effect, f.mitigation, f.validation].join(' '));
        }
        btn(
          card,
          'Build this concept',
          () =>
            ask(
              'draft',
              'Create a CAD preview of the selected concept “' +
                c.name +
                '” against the current brief.',
              c.id,
            ),
          'accent',
        ).disabled = doc.reviewStale;
        if (doc.evidence?.[c.id]) cards.set(doc.evidence[c.id], { label: c.name });
      }
      list(report, 'Open questions', review.questions);
      if (review.requirements?.length) table(section(report, 'Requirements'), review.requirements);
    }
    for (const o of doc.options || []) cards.set(o.id, o);
    if (!cards.size) return el(report, 'p', 'CAD previews appear here when available.');
    el(report, 'h3', 'CAD previews');
    const grid = el(report, 'div', null, 'comparison');
    for (const [key, o] of cards) {
      if (!p.isConnected) return;
      const card = el(grid, 'section', null, 'workflow');
      el(card, 'h3', o.label + (key === id ? ' · Viewing' : ''));
      const info = await rpc('optionInfo', { run: key });
      if (info.glb)
        await previewModel(info.glb, (parts) => {
          const canvas = el(card, 'canvas', null, 'optionDrawing');
          canvas.setAttribute('aria-label', o.label);
          guideDrawings(parts)(canvas, { visible: ['model'], added: [] }, 540, 310);
        });
      el(
        card,
        'p',
        [
          info.status,
          info.solids != null ? info.solids + ' solids' : '',
          info.mass_g != null ? Number(info.mass_g).toFixed(1) + ' g' : '',
          info.interference_count != null ? info.interference_count + ' overlaps' : '',
        ]
          .filter(Boolean)
          .join(' · '),
      );
      list(
        card,
        'Review',
        info.issues?.map((issue) => issue.message || issue.title || String(issue)),
      );
      const actions = row(card);
      btn(actions, 'View in 3D', () => open('optionInfo', { run: key, open: true }));
      if (o.id)
        btn(actions, 'Apply option', () => open('apply', { id: key }), 'accent').disabled =
          !o.ready;
    }
  }

  function receipts(p) {
    for (const item of [...(doc.fabrication || [])].reverse()) {
      if (item.run !== id) continue;
      const d = section(p, item.label, true);
      el(d, 'p', item.warning);
      for (const f of item.files) {
        const actions = row(d);
        if (/\.(form|stl|3mf)$/i.test(f.filename)) {
          const vendor = /\.form$/i.test(f.filename) ? 'PreForm' : 'Bambu Studio';
          btn(actions, 'Open in ' + vendor, () =>
            rpc('printerOpen', { run: id, folder: item.folder, name: f.filename }),
          );
        }
        btn(actions, f.filename + ' · Save as…', async () => {
          const result = await rpc('savePrepared', {
            run: id,
            folder: item.folder,
            name: f.filename,
          });
          if (result) status('Saved ' + result.saved);
        });
      }
    }
  }
  async function prepare(data, args) {
    const receipt = await rpc('manufacture', { run: id, revision: data.revision, ...args });
    (doc.fabrication ??= []).push(receipt);
    await show('Files');
    status(receipt.label + ' · Files ready');
  }
  function equipment(p, inventory) {
    const d = section(p, 'Manage equipment & suppliers');
    const entries = inventory.machines;
    const machine = chooser(row(d), [['', 'Add equipment'], ...entries.map((i) => [i.id, i.name])]);
    const bar = row(d);
    const name = field(bar, 'Name', '');
    const method = chooser(
      bar,
      Object.entries(processes).filter(([key]) => key !== 'bom'),
    );
    const width = field(bar, 'Width mm', 256, 'number'),
      depth = field(bar, 'Depth mm', 256, 'number');
    async function save(remove) {
      const key = machine.value || crypto.randomUUID();
      const machines = entries.filter((i) => i.id !== key);
      if (!remove)
        machines.push({
          id: key,
          name: name.value,
          process: method.value,
          width: +width.value,
          depth: +depth.value,
        });
      await rpc('equipment', {
        list: {
          machines,
          selected: remove ? (inventory.selected === key ? null : inventory.selected) : key,
        },
      });
      await show('Manufacturing');
    }
    btn(bar, 'Save equipment', () => save(false));
    const remove = btn(bar, 'Remove', () => save(true));
    function update() {
      const choice = entries.find((i) => i.id === machine.value);
      name.value = choice?.name || '';
      method.value = choice?.process || 'print';
      width.value = choice?.width ?? 256;
      depth.value = choice?.depth ?? 256;
      remove.disabled = !choice;
    }
    machine.onchange = update;
    update();
  }
  async function manufacturing(p, selection) {
    if (!id || doc.board) return el(p, 'p', 'Open a CAD design to prepare manufacturing files.');
    const data = await rpc('guide', { run: id });
    const inventory = await rpc('equipment');
    const items = data.items.filter((i) => i.id.startsWith('part:'));
    const bar = row(p);
    btn(bar, 'Assembly guide', () => show('Make'));
    btn(bar, 'Compare costs', () => show('Purchasing'));
    btn(bar, 'Export assembly BOM', () => prepare(data, { choice: { process: 'bom' } }));
    equipment(p, inventory);
    if (items.length) {
      const area = el(p, 'section', null, 'workflow');
      el(area, 'h3', 'Prepare part files');
      const r = row(area);
      const part = chooser(
        r,
        items.map((i) => [i.id, i.quantity + ' × ' + i.item]),
      );
      if (items.some((i) => i.id === selection?.part)) part.value = selection.part;
      const process = chooser(
        r,
        Object.entries(processes).filter(([key]) => key !== 'bom'),
      );
      process.value =
        selection?.process ||
        inventory.machines.find((i) => i.id === inventory.selected)?.process ||
        'print';
      const note = el(area, 'p'),
        machines = el(area, 'p');
      const specs = row(area);
      const fields = {
        material: field(specs, 'Material / stock', ''),
        finish: field(specs, 'Finish', ''),
        tolerances: field(specs, 'Tolerances', ''),
      };
      for (const f of Object.values(fields)) f.maxLength = 100;
      const actions = row(area);
      btn(
        actions,
        'Prepare files',
        async () => {
          const choice = { part: part.value, process: process.value };
          for (const [k, input] of Object.entries(fields))
            if (input.value.trim()) choice[k] = input.value.trim();
          await prepare(data, { choice });
        },
        'accent',
      );
      const plate = btn(actions, 'Arrange on plate', () =>
        show('Plate', items.find((i) => i.id === part.value).occurrences),
      );
      const refresh = () => {
        const m = process.value;
        plate.hidden = m !== 'print';
        note.textContent =
          {
            print: 'Editable 3MF and STL for your slicer',
            supplier: 'Part files and local quote package',
            sheet: 'Sheet layout and bend information when available',
          }[m] ||
          'CAD and process review files for ' +
            processes[m] +
            '. Flat profiles require suitable geometry.';
        const matches = inventory.machines.filter((i) => i.process === m).map((i) => i.name);
        machines.textContent = matches.length
          ? 'In your workshop · ' + matches.join(', ')
          : 'No saved equipment for this process.';
      };
      process.onchange = refresh;
      refresh();
      el(area, 'small', 'Review files locally. No orders, uploads or machine commands.');
    }
    if (data.materials?.length) table(section(p, 'Materials'), data.materials);
    receipts(p);
  }
  async function purchasing(p, refresh = false) {
    if (!id || doc.board) return el(p, 'p', 'Open a CAD design to review the parts list.');
    const bill = await rpc('purchasing', { run: id, refresh });
    const { settings, production: plan } = bill;
    const bar = row(p);
    btn(bar, 'Refresh supplier prices', () => show('Purchasing', true));
    btn(bar, 'Export parts CSV…', () => rpc('partsCsv', { run: id }));
    btn(bar, 'Manufacturing', () => show('Manufacturing'));
    el(p, 'p', bill.scope);
    const prefs = section(p, 'Suppliers & part numbers');
    const checkRow = row(prefs);
    const vendors = settings.stores.map((vendor) => {
      const label = el(checkRow, 'label');
      const box = el(label, 'input');
      box.type = 'checkbox';
      box.checked = settings.enabled.includes(vendor);
      label.append(' ' + vendor);
      return [box, vendor];
    });
    const save = async (change) => {
      await rpc('purchasing', { run: id, settings: change });
      await show('Purchasing', true);
    };
    btn(checkRow, 'Save suppliers & refresh', () =>
      save({ enabled: vendors.filter(([b]) => b.checked).map(([, v]) => v) }),
    );
    const bought = bill.items.filter((i) => i.method === 'buy');
    if (bought.length) {
      const link = row(prefs);
      const part = chooser(
          link,
          bought.map((i) => [i.id, i.item]),
        ),
        vendor = chooser(
          link,
          settings.stores.map((v) => [v, v]),
        );
      const sku = field(link, 'SKU', '');
      function fill() {
        const data = settings.links[part.value] || bought.find((i) => i.id === part.value);
        vendor.value = settings.stores.includes(data?.vendor) ? data.vendor : settings.stores[0];
        sku.value = data?.sku || '';
      }
      part.onchange = fill;
      fill();
      btn(link, 'Link & refresh', () =>
        save({ item: part.value, vendor: vendor.value, sku: sku.value }),
      );
      btn(link, 'Remove link', () => save({ item: part.value, sku: '' }));
    } else el(prefs, 'p', 'Supplier links are available for purchased items.');
    const order = section(p, 'Parts & supplier prices', !plan?.parts?.length);
    table(
      order,
      bill.items.map((i) => ({
        part: i.item,
        quantity: i.quantity,
        route: i.method,
        supplier: i.vendor || '—',
        sku: i.sku || '—',
        ordered: i.ordered_units,
        total: i.total_minor == null ? 'Needs price' : dollars(i.total_minor) + ' ' + i.currency,
        basis: i.basis,
        note: i.note,
      })),
    );
    for (const i of bill.items)
      if (i.product_url?.startsWith('https://'))
        btn(row(order), i.item + ' · View supplier', () =>
          rpc('supplierPage', { url: i.product_url }),
        );
    if (!plan?.parts?.length) return;
    const key = doc.project + '/' + id;
    if (!plans.has(key))
      plans.set(key, { volume: plan.totals[0].volume, picks: new Map(), quotes: new Map() });
    const state = plans.get(key);
    el(p, 'h3', 'Buy or make');
    el(p, 'p', plan.scope);
    const controls = row(p);
    const volume = chooser(
      controls,
      plan.totals.map((t) => [
        String(t.volume),
        t.volume.toLocaleString() + (t.volume === 1 ? ' build' : ' builds'),
      ]),
    );
    volume.value = String(state.volume);
    const query = field(controls, 'Find part', '', 'search');
    const filter = chooser(controls, [
      ['all', 'All parts'],
      ['missing', 'Missing prices'],
      ['catalog', 'Buy'],
      ['make', 'Make'],
      ['other', 'Outsource'],
    ]);
    function lines() {
      const result = [];
      for (const total of plan.totals)
        for (const part of plan.parts) {
          const k = total.volume + '/' + part.id;
          const selected = state.picks.get(k) ?? total.choices[part.id];
          const current = part.routes.find((r) => r.id === selected) || part.routes[0];
          for (const route of part.routes) {
            const lot = route.lots.find((l) => l.volume === total.volume);
            const quoteKey = k + '/' + route.id;
            const quote = state.quotes.get(quoteKey);
            const batch = quote ?? lot.batch;
            const source = bill.items.find((item) => item.id === part.id);
            const supplier = route.id === 'catalog' ? source : {};
            const match = part.name.toLowerCase().includes(query.value.trim().toLowerCase());
            result.push({
              part,
              route,
              k,
              lot,
              batch,
              quoteKey,
              quote,
              active: route === current,
              match,
              csv: {
                item: part.name,
                quantity: part.count,
                volume: total.volume,
                required: lot.required,
                method: route.title,
                selected: route === current ? 'yes' : 'no',
                ordered_units: lot.ordered,
                unit_usd: dollars(batch == null ? null : batch / lot.ordered),
                batch_usd: dollars(batch),
                days: route.days,
                basis: quote != null ? 'Manual batch quote' : route.basis,
                vendor: supplier?.vendor,
                sku: supplier?.sku,
                product_url: supplier?.product_url,
                note: route.change,
              },
            });
          }
        }
      return result;
    }
    const draw = guideDrawings(preview());
    const summary = el(p, 'div', null, 'workflow');
    const cards = el(p, 'div');
    const exportRows = (rows) => {
      if (!rows.length) throw Error('No matching parts.');
      return rpc('partsCsv', { run: id, comparison: rows.map((r) => r.csv) });
    };
    btn(controls, 'Export selection…', () => exportRows(filtered(lines())));
    btn(controls, 'Export all comparisons…', () => exportRows(lines()));
    btn(controls, 'Reset this quantity', () => {
      for (const item of lines())
        if (item.lot.volume === state.volume) {
          state.picks.delete(item.k);
          state.quotes.delete(item.quoteKey);
        }
      render();
    });
    el(section(p, 'Cost assumptions'), 'p', plan.assumptions);
    function filtered(all) {
      return all.filter(
        (l) =>
          l.lot.volume === state.volume &&
          l.active &&
          l.match &&
          (filter.value === 'all' ||
            (filter.value === 'missing' && l.batch == null) ||
            filter.value === l.route.id ||
            (filter.value === 'other' && !['catalog', 'make'].includes(l.route.id))),
      );
    }
    function render() {
      summary.replaceChildren();
      cards.replaceChildren();
      const all = lines(),
        active = all.filter((l) => l.active && l.lot.volume === state.volume);
      const missing = active.filter((l) => l.batch == null).length;
      const total = active.reduce((n, l) => n + (l.batch ?? 0), 0);
      el(
        summary,
        'b',
        missing === active.length
          ? 'No priced parts'
          : usd(total) + ' known cost · ' + usd(total / state.volume) + ' per build',
      );
      el(
        summary,
        'small',
        missing +
          ' missing prices excluded · Estimates in USD. Choices and quotes last for this session.',
      );
      const rows = filtered(all);
      if (!rows.length) el(cards, 'p', 'No matching parts.');
      for (const { part, route, k, lot, batch, quote, quoteKey } of rows) {
        const card = el(cards, 'section', null, 'workflow');
        const header = row(card);
        if (part.occurrences.length) {
          const image = el(header, 'canvas', null, 'componentThumb');
          image.setAttribute('aria-label', part.name);
          if (!draw(image, { visible: part.occurrences.slice(0, 1), added: [] }, 144, 96))
            image.remove();
        }
        el(header, 'b', part.count + ' × ' + part.name, 'grow');
        const pick = chooser(
          header,
          part.routes.map((r) => [r.id, r.title]),
        );
        pick.value = route.id;
        pick.onchange = () => {
          state.picks.set(k, pick.value);
          render();
        };
        el(header, 'strong', usd(batch));
        el(
          card,
          'p',
          [
            part.family,
            part.grams != null ? Number(part.grams.toFixed(2)) + ' g' : '',
            lot.required + ' needed',
            lot.ordered + ' to order in packs of ' + route.pack,
            route.days != null ? route.days + ' days to start' : '',
          ]
            .filter(Boolean)
            .join(' · '),
        );
        el(card, 'small', route.basis + ' · ' + part.check);
        const actions = row(card);
        if (part.occurrences.length) btn(actions, 'Locate', () => focus(part.occurrences));
        if (part.has_stl) btn(actions, 'Add to plate', () => show('Plate', part.occurrences));
        if (part.id.startsWith('part:'))
          btn(actions, 'Prepare files', () =>
            show('Manufacturing', {
              part: part.id,
              process: route.id === 'make' ? 'print' : 'supplier',
            }),
          );
        const compare = section(card, 'Compare methods & enter quote');
        if (route.change) {
          el(compare, 'p', route.change);
          btn(compare, 'Draft change in chat', () =>
            draft(
              'Preview a manufacturing change for ' +
                part.name +
                ' (' +
                part.id +
                ') at ' +
                state.volume +
                ' builds using ' +
                route.title +
                '. ' +
                route.change +
                ' ' +
                part.check +
                ' Treat process and material as unverified assumptions. Preserve the original CAD.',
            ),
          );
        }
        const fields = row(compare);
        const price = field(
          fields,
          'Batch quote USD',
          quote == null ? '' : dollars(quote),
          'number',
        );
        price.min = 0;
        price.step = '.01';
        btn(fields, 'Use quote', () => {
          if (
            !price.value ||
            !price.checkValidity() ||
            !Number.isSafeInteger(Math.round(+price.value * 100))
          )
            throw Error('Enter the total batch price in USD.');
          state.quotes.set(quoteKey, Math.round(+price.value * 100));
          render();
        });
        if (quote != null)
          btn(fields, 'Remove quote', () => {
            state.quotes.delete(quoteKey);
            render();
          });
        table(
          compare,
          part.routes.map((r) => {
            const row = { method: r.title };
            for (const l of all.filter((l) => l.route === r && l.part === part))
              row[l.lot.volume.toLocaleString() + ' builds'] = usd(l.batch);
            return {
              ...row,
              minimum: r.minimum,
              setup: usd(r.setup),
              tooling: usd(r.tooling),
              freight: usd(r.freight),
              basis: r.basis,
              change: r.change,
            };
          }),
        );
      }
    }
    volume.onchange = () => {
      state.volume = +volume.value;
      render();
    };
    filter.onchange = render;
    query.oninput = render;
    render();
  }
  return { options, purchasing, manufacturing, receipts, prepare };
}
