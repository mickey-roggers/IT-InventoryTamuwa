"use client"

import { useDeferredValue, useEffect, useState } from "react"
import { usePathname, useRouter, useSearchParams } from "next/navigation"
import useSWR from "swr"
import { ChevronLeft, ChevronRight, Download, Search, X } from "lucide-react"

import { CreateResourceDialog, type FormField } from "@/components/create-resource-dialog"
import { PageHeader } from "@/components/page-header"
import { useAuth } from "@/components/providers/auth-provider"
import { Button } from "@/components/tailwind/button"
import { Card, CardContent } from "@/components/tailwind/card"
import { Input } from "@/components/tailwind/input"
import { Skeleton } from "@/components/tailwind/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/tailwind/table"
import { apiFetch, unpackResults } from "@/lib/api"
import type { Paginated } from "@/lib/types"
import { cn } from "@/lib/utils"

export type Column<T> = {
  label: string
  render: (item: T, context: { refresh: () => void; rowHref?: string }) => React.ReactNode
  className?: string
}

export type ResourceFilter = {
  name: string
  label: string
  options: { label: string; value: string }[]
}

export function ResourcePage<T>({ title, description, eyebrow, endpoint, searchPlaceholder, emptyMessage, columns, create, rowHref, filters = [], ordering = [], exportUrl, preserveListState = false }: { title: string; description: string; eyebrow?: string; endpoint: string; searchPlaceholder: string; emptyMessage: string; columns: Column<T>[]; create?: { title: string; description: string; fields?: FormField[]; buttonLabel?: string; adminOnly?: boolean; transformPayload?: (payload: Record<string, unknown>) => Record<string, unknown>; render?: (onCreated: () => void) => React.ReactNode }; rowHref?: (item: T) => string; filters?: ResourceFilter[]; ordering?: { label: string; value: string }[]; exportUrl?: string; preserveListState?: boolean }) {
  const router = useRouter()
  const pathname = usePathname()
  const searchParams = useSearchParams()
  const { user } = useAuth()
  const [search, setSearch] = useState(() => searchParams.get("search") || "")
  const [filterValues, setFilterValues] = useState<Record<string, string>>(() => Object.fromEntries(filters.map((filter) => [filter.name, searchParams.get(filter.name) || ""])))
  const [order, setOrder] = useState(() => searchParams.get("ordering") || "")
  const deferredSearch = useDeferredValue(search)
  const [page, setPage] = useState(() => {
    const requestedPage = Number(searchParams.get("page") || "1")
    return Number.isInteger(requestedPage) && requestedPage > 0 ? requestedPage : 1
  })
  const viewQuery = new URLSearchParams()
  if (search) viewQuery.set("search", search)
  Object.entries(filterValues).forEach(([name, value]) => { if (value) viewQuery.set(name, value) })
  if (order) viewQuery.set("ordering", order)
  if (page > 1) viewQuery.set("page", String(page))
  const viewQueryString = viewQuery.toString()
  const currentQueryString = searchParams.toString()
  const listHref = `${pathname}${viewQueryString ? `?${viewQueryString}` : ""}`

  useEffect(() => {
    if (currentQueryString !== viewQueryString) {
      router.replace(listHref, { scroll: false })
    }
  }, [currentQueryString, listHref, router, viewQueryString])

  const query = new URLSearchParams({ page: String(page) })
  if (deferredSearch) query.set("search", deferredSearch)
  Object.entries(filterValues).forEach(([name, value]) => { if (value) query.set(name, value) })
  if (order) query.set("ordering", order)
  const key = `${endpoint}?${query}`
  const { data, error, isLoading, mutate } = useSWR<Paginated<T> | T[]>(key, apiFetch, { keepPreviousData: true })
  const rows = unpackResults(data)
  const count = Array.isArray(data) ? data.length : data?.count || 0
  const hasNext = Array.isArray(data) ? false : Boolean(data?.next)
  const hasPrevious = page > 1
  const isAdmin = Boolean(user?.is_staff || user?.is_superuser || user?.profile?.role === "admin" || user?.profile?.role === "super_admin")
  const canCreate = create && (!create.adminOnly || isAdmin)
  const hasActiveFilters = Boolean(search || order || Object.values(filterValues).some(Boolean))

  function detailHref(item: T) {
    const href = rowHref?.(item)
    if (!href || !preserveListState) return href
    return `${href}${href.includes("?") ? "&" : "?"}returnTo=${encodeURIComponent(listHref)}`
  }

  async function downloadExport() {
    if (!exportUrl) return
    const exportQuery = new URLSearchParams()
    if (deferredSearch) exportQuery.set("search", deferredSearch)
    Object.entries(filterValues).forEach(([name, value]) => { if (value) exportQuery.set(name, value) })
    if (order) exportQuery.set("ordering", order)
    const separator = exportUrl.includes("?") ? "&" : "?"
    const response = await fetch(`/api/backend/${exportUrl.replace(/^\//, "")}${separator}${exportQuery.toString()}`)
    if (!response.ok) {
      throw new Error(`Export failed (${response.status})`)
    }
    const blob = await response.blob()
    const href = URL.createObjectURL(blob)
    const anchor = document.createElement("a")
    anchor.href = href
    anchor.download = response.headers.get("content-disposition")?.match(/filename="?([^";]+)"?/)?.[1] || "export.xlsx"
    document.body.appendChild(anchor)
    anchor.click()
    anchor.remove()
    URL.revokeObjectURL(href)
  }

  return (
    <>
      <PageHeader title={title} description={description} eyebrow={eyebrow} actions={(canCreate || exportUrl) ? <div className="flex flex-wrap gap-2">{exportUrl && <Button variant="outline" onClick={() => void downloadExport()}><Download />Export</Button>}{canCreate && (create.render ? create.render(() => { void mutate() }) : <CreateResourceDialog endpoint={endpoint} buttonLabel={create.buttonLabel || `Add ${title.toLowerCase()}`} title={create.title} description={create.description} fields={create.fields || []} transformPayload={create.transformPayload} onCreated={() => { void mutate() }} />)}</div> : undefined} />
      <Card className="overflow-hidden border-border/70 shadow-sm">
        <div className="flex flex-col justify-between gap-3 border-b px-4 py-4 xl:flex-row xl:items-center">
          <div className="relative w-full sm:max-w-sm"><Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" /><Input value={search} onChange={(event) => { setSearch(event.target.value); setPage(1) }} placeholder={searchPlaceholder} className="pl-9 pr-9" />{search && <Button variant="ghost" size="icon-xs" className="absolute right-2 top-1/2 -translate-y-1/2" onClick={() => { setSearch(""); setPage(1) }} aria-label="Clear search"><X /></Button>}</div>
          <div className="flex flex-wrap items-center gap-2">
            {filters.map((filter) => <select key={filter.name} aria-label={filter.label} value={filterValues[filter.name] || "__all__"} onChange={(event) => { const value = event.target.value; setFilterValues((previous) => ({ ...previous, [filter.name]: value === "__all__" ? "" : value })); setPage(1) }} className="h-8 rounded-md border border-input bg-background px-2 text-sm"><option value="__all__">All {filter.label}</option>{filter.options.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select>)}
            {ordering.length > 0 && <select aria-label="Sort by" value={order || "__default__"} onChange={(event) => { const value = event.target.value; setOrder(value === "__default__" ? "" : value); setPage(1) }} className="h-8 rounded-md border border-input bg-background px-2 text-sm"><option value="__default__">Default order</option>{ordering.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select>}
            {hasActiveFilters && <Button variant="ghost" size="sm" onClick={() => { setSearch(""); setFilterValues({}); setOrder(""); setPage(1) }}><X />Clear</Button>}
            <p className="ml-1 text-xs text-muted-foreground"><span className="font-mono font-medium text-foreground">{count}</span> records</p>
          </div>
        </div>
        <CardContent className="p-0">
          {isLoading ? (
            <div className="space-y-3 p-5">{Array.from({ length: 6 }).map((_, index) => <Skeleton key={index} className="h-10 w-full" />)}</div>
          ) : error ? (
            <div className="p-12 text-center"><p className="font-medium text-destructive">Could not load this data</p><p className="mt-1 text-sm text-muted-foreground">Make sure the Django backend is running and accessible.</p></div>
          ) : rows.length === 0 ? (
            <div className="p-14 text-center"><p className="font-medium">Nothing here yet</p><p className="mt-1 text-sm text-muted-foreground">{emptyMessage}</p></div>
          ) : (
            <div className="overflow-x-auto"><Table><TableHeader><TableRow>{columns.map((column, index) => <TableHead key={index} className={column.className}>{column.label}</TableHead>)}</TableRow></TableHeader><TableBody>{rows.map((item, rowIndex) => <TableRow key={rowIndex} onClick={() => { const href = detailHref(item); if (href) router.push(href) }} className={cn(detailHref(item) && "cursor-pointer")}>{columns.map((column, columnIndex) => <TableCell key={columnIndex} className={column.className}>{column.render(item, { refresh: () => void mutate(), rowHref: detailHref(item) })}</TableCell>)}</TableRow>)}</TableBody></Table></div>
          )}
        </CardContent>
        {(hasPrevious || hasNext) && <div className="flex items-center justify-end gap-2 border-t px-4 py-3"><Button variant="outline" size="sm" disabled={!hasPrevious} onClick={() => setPage((value) => Math.max(1, value - 1))}><ChevronLeft />Previous</Button><Button variant="outline" size="sm" disabled={!hasNext} onClick={() => setPage((value) => value + 1)}>Next<ChevronRight /></Button></div>}
      </Card>
    </>
  )
}
