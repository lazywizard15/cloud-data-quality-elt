export interface Workspace {id:string;name:string;role:'operator'|'viewer'}
export interface Dataset {id:string;name:string;bytes:number;created_at:number;format:string;sha256:string}
export interface Rules {min_quantity:number;max_quantity:number;max_discount:number;max_failure_rate:number}
export interface Stats {total:number;valid:number;quarantined:number;duplicates:number;failure_rate:number;alert:boolean;reason_counts:Record<string,number>;validation_seconds:number;rows_per_second:number}
export interface Run {id:string;dataset_id:string;status:'queued'|'running'|'succeeded'|'failed';attempt:number;rules:Rules;created_at:number;started_at?:number;finished_at?:number;stats?:Stats;error?:string}
export interface Issue {row_number:number;reasons:string[];record:Record<string,unknown>}
export const defaults:Rules={min_quantity:1,max_quantity:10000,max_discount:1,max_failure_rate:.05}
export async function api<T>(token:string,path:string,init:RequestInit={}):Promise<T>{
  const headers=new Headers(init.headers);headers.set('Authorization','Bearer '+token)
  if(init.body && !(init.body instanceof FormData))headers.set('Content-Type','application/json')
  const response=await fetch('/api/v1'+path,{...init,headers})
  if(!response.ok){const e=await response.json().catch(()=>({}));throw new Error(typeof e.detail==='string'?e.detail:'Request failed ('+response.status+')')}
  return response.json()
}
