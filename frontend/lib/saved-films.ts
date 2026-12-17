import { parse, type DefaultTreeAdapterTypes as Tree } from 'parse5'
import type { ExportRows } from './score'

const PAGE_SIZE = 72
const MiB = 1024 * 1024
type Element = Tree.Element
const attr = (el: Element, key: string) => el.attrs.find(a => a.name === key)?.value ?? ''
const has = (el: Element, name: string) => attr(el, 'class').split(/\s+/).includes(name)
const children = (node: Tree.ParentNode) => node.childNodes.filter((n): n is Element => 'tagName' in n)

// parse5 produces plain objects. Do not insert saved markup into the DOM, resolve
// resources, or evaluate scripts. Iteration avoids recursion on nested markup.
function elements(root: Tree.ParentNode) {
  const all = children(root)
  for (let i = 0; i < all.length; i++) {
    for (const child of children(all[i])) all.push(child)
  }
  return all
}

function pageNumber(url: string, username: string): number {
  const match = /^https:\/\/(?:www\.)?letterboxd\.com\/([a-z0-9_]+)\/films\/(?:page\/([1-9]\d{0,2})\/)?$/i.exec(url)
  if (!match || match[1].toLowerCase() !== username.toLowerCase()) {
    throw new Error('Save only unfiltered Letterboxd Films pages for the same username.')
  }
  return Number(match[2] ?? 1)
}

function identify(html: string, nodes: Element[], username: string) {
  const saved = /^\s*(?:<!doctype html>\s*)?<!--\s*saved from url=\(\d+\)(\S+?)\s*-->/i.exec(html.slice(0, 1024))
  const urls = saved ? [saved[1]] : []
  for (const node of nodes) {
    if (node.tagName === 'link' && attr(node, 'rel') === 'canonical') urls.push(attr(node, 'href'))
    if (node.tagName === 'meta' && attr(node, 'property') === 'og:url') urls.push(attr(node, 'content'))
  }
  // Sites may reuse the profile or list root in social metadata across all
  // pages. Only a specific saved address can disambiguate those defaults.
  const numbers = new Set<number>()
  for (const url of urls) {
    const generic = /^https:\/\/(?:www\.)?letterboxd\.com\/([a-z0-9_]+)\/(?:films\/)?$/i.exec(url)
    if (saved && url !== saved[1] && generic?.[1].toLowerCase() === username.toLowerCase()) continue
    numbers.add(pageNumber(url, username))
  }
  if (numbers.size !== 1) throw new Error('Cannot verify this page’s original Films URL. Save the page again in Chrome.')
  return Array.from(numbers)[0]
}

function poster(item: Element, username: string): ExportRows[number] {
  const nodes = [item, ...elements(item)]
  const slugs = new Set<string>()
  let title = '', alt = ''
  let rating: number | null = null
  for (const node of nodes) {
    const target = attr(node, 'data-target-link')
    const link = target || (node.tagName === 'a' ? attr(node, 'href') : '')
    const filmLink = /^(?:https:\/\/(?:www\.)?letterboxd\.com)?\/(?:([a-z0-9_]{1,40})\/)?film\/([a-z0-9_-]+|film:\d+)\/?$/i.exec(link)
    if ((target && !filmLink) || (filmLink?.[1] && filmLink[1].toLowerCase() !== username.toLowerCase())) {
      throw new Error('Could not verify a film link for this profile in the saved grid.')
    }
    if (filmLink) slugs.add(filmLink[2])
    for (const name of ['data-film-slug', 'data-item-slug']) {
      if (attr(node, name)) slugs.add(attr(node, name))
    }
    title ||= attr(node, 'data-item-name') || attr(node, 'data-film-name')
    if (node.tagName === 'img') alt ||= attr(node, 'alt').replace(/^Poster for /, '')
    if (has(node, 'rating') || has(node, 'poster-viewingdata') || node.tagName === 'p') {
      const rated = /(?:^|\s)rated-([1-9]|10)(?:\s|$)/.exec(attr(node, 'class'))
      const text = node.childNodes.map(n => 'value' in n ? n.value : '').join('')
      const stars = (text.match(/★/g)?.length ?? 0) + (text.includes('½') ? 0.5 : 0)
      if (rated) rating = Number(rated[1]) / 2
      else if (stars > 0 && stars <= 5) rating ??= stars
    }
  }
  const [slug] = Array.from(slugs)
  if (slugs.size !== 1 || !/^(?:[a-z0-9_-]{1,512}|film:\d{1,16})$/i.test(slug)) {
    throw new Error('A poster is missing or ambiguous. Let the entire film grid load before saving.')
  }
  title = (title || alt || attr(item, 'title') || slug.replace(/-/g, ' ')).trim()
  const year = /\((\d{4})\)$/.exec(title)
  return { slug, title: year ? title.slice(0, year.index).trim() : title, year: year ? Number(year[1]) : null, user_rating: rating }
}

function readPage(html: string, username: string, total: number) {
  const nodes = elements(parse(html))
  const page = identify(html, nodes, username)
  const last = Math.ceil(total / PAGE_SIZE)
  const items = nodes.filter(node => {
    const parent = node.parentNode
    if (node.tagName !== 'li' || !parent || !('tagName' in parent)) return false
    return has(parent, 'poster-list') || has(parent, 'poster-grid') || has(node, 'poster-container')
      || has(node, 'poster-grid-item') || (has(parent, 'grid') && has(node, 'griditem'))
  })
  if (page > last || items.length !== Math.min(PAGE_SIZE, total - (page - 1) * PAGE_SIZE)
    || new Set(items.map(item => item.parentNode)).size !== 1) {
    throw new Error('The film grid does not match the expected total. Check every page and the watched count.')
  }

  const pagination = nodes.filter(n => has(n, 'pagination'))
  const navigation = pagination.length ? pagination.flatMap(elements) : nodes
  const next = navigation.filter(node => node.tagName === 'a' && has(node, 'next') && !!attr(node, 'href'))
  const disabled = navigation.some(n => has(n, 'paginate-disabled') && children(n).some(c => has(c, 'next')))
  if (page < last) {
    if (disabled || !next.length || next.some(node => {
      const url = attr(node, 'href')
      return pageNumber(url.startsWith('/') ? 'https://letterboxd.com' + url : url, username) !== page + 1
    })) throw new Error('Cannot verify the next page in this film list.')
  } else if (next.length || (!disabled && (page > 1 || items.length === PAGE_SIZE || nodes.some(n => has(n, 'pagination'))))) {
    throw new Error('Cannot verify the final page. Check the watched count and save the complete film list.')
  }
  return { page, rows: items.map(item => poster(item, username)) }
}

export async function readSavedFilms(files: File[], username: string, expectedTotal: number): Promise<ExportRows> {
  if (!/^[a-z0-9_]{1,40}$/i.test(username) || !Number.isInteger(expectedTotal) || expectedTotal < 1 || expectedTotal > 30000) {
    throw new Error('Enter a Letterboxd username and an exact watched count of 1 to 30,000.')
  }
  const count = Math.ceil(expectedTotal / PAGE_SIZE)
  if (files.length !== count) throw new Error(`Select all ${count} saved Films pages, one file per page.`)
  if (files.some(f => !/\.html?$/i.test(f.name) || f.size > 4 * MiB)
    || files.reduce((bytes, f) => bytes + f.size, 0) > 128 * MiB) {
    throw new Error('Choose HTML files up to 4 MB each and 128 MB combined.')
  }

  const pages = new Map<number, ExportRows>()
  // Process one file at a time so the parse trees are never retained together.
  for (const file of files) {
    const { page, rows } = readPage(await file.text(), username, expectedTotal)
    if (pages.has(page)) throw new Error('A saved page was selected twice. Choose one copy of each page.')
    pages.set(page, rows)
  }
  const rows = Array.from(pages).sort(([a], [b]) => a - b).flatMap(([, films]) => films)
  if (rows.length !== expectedTotal || new Set(rows.map(f => f.slug)).size !== expectedTotal) {
    throw new Error('Repeated or missing films. Save all pages again from the same profile.')
  }
  return rows
}
