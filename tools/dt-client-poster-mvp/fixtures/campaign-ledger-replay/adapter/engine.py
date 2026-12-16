"""Public-facts-only offline calculator. No model, network, side effects or key imports.
calculate_suite is deliberately not invoked by import or CLI. Caller must preserve
raw campaign response BEFORE explicitly invoking it on a frozen public directory.
Scope: the structural dialect of public execution_contract v1; not a live engine.
"""
from copy import deepcopy
from datetime import datetime
from fractions import Fraction
from hashlib import sha256
from itertools import combinations, product
from pathlib import Path
import json

class Unproven(ValueError): pass
class Ineligible(Unproven): pass

def integer(x, field='amount'):
    if type(x) is not int or x < 0: raise Unproven('missing/invalid nonnegative integer: '+field)
    return x

def half_up(n, d=10000):
    integer(n); integer(d)
    if not d: raise Unproven('zero divisor')
    return (2*n+d)//(2*d)

def rate(n,bps): return half_up(integer(n)*integer(bps))

def lrm(total, weights):
    integer(total)
    for w in weights: integer(w)
    den=sum(weights)
    if not den:
        if total: raise Unproven('nonzero allocation with zero weights')
        return [0]*len(weights)
    out=[total*w//den for w in weights]
    for i in sorted(range(len(weights)),key=lambda i:(-(total*weights[i]%den),i))[:total-sum(out)]:out[i]+=1
    assert sum(out)==total
    return out

def all_round_allocations(total,weights):
    den=sum(weights); lows=[total*w//den for w in weights]
    eligible=[i for i,w in enumerate(weights) if total*w%den]
    for chosen in combinations(eligible,total-sum(lows)):
        a=lows[:]
        for i in chosen:a[i]+=1
        yield a

def costs(d):
    if not isinstance(d,dict) or not d:raise Unproven('cost ledger missing')
    return {k:integer(v,'costs.'+k) for k,v in d.items() if k.endswith('_minor')}

def first(d,keys):
    for k in keys:
        if k in d:return integer(d[k],k)
    raise Unproven('missing one of '+','.join(keys))

def units(f):
    """Sorted SKU/unit order implements the public default tie rule."""
    rows=[]
    for item in sorted(f.get('items',[f.get('sku',{})]),key=lambda x:x['sku_id']):
        q=integer(item.get('quantity'),'quantity')
        if not q:raise Unproven('zero quantity')
        for i in range(q):
            co=item.get('unit_costs',[None]*q)[i] if 'unit_costs' in item else item.get('costs_per_unit',item.get('costs',f.get('costs_per_unit')))
            if co is None and 'costs' in f:
                # Whole-order costs allocated exactly for the per-unit working ledger.
                co={k:lrm(integer(v),[1]*sum(x['quantity'] for x in (f['items'] if 'items' in f else [f['sku']])))[len(rows)] for k,v in f['costs'].items() if k.endswith('_minor')}
            rows.append({'sku_id':item['sku_id'],'quantity':1,'unit_id':item['sku_id']+'#'+str(i+1),'item':item,'costs':costs(co) if co is not None else {},'seller_discount_minor':0,'bmsm_discount_minor':0,'merchant_coupon_minor':0,'platform_reimbursement_minor':0})
    return rows

def select_price(item,market,selected):
    if 'price_candidates' in item:
        candidates=[x for x in item['price_candidates'] if x.get('eligible') is True]
        rank={'platform_single_item':0,'seller_single_item_reduction':1}
        if any(x['tool_type'] not in rank for x in candidates):raise Unproven('unsupported single-item priority')
        candidates.sort(key=lambda x:rank[x['tool_type']])
        if not candidates or len([x for x in candidates if rank[x['tool_type']]==rank[candidates[0]['tool_type']]])!=1:raise Unproven('single-item priority unresolved')
        win=candidates[0];selected.add(win['tool_id']);return integer(win['price_minor'])
    direct=['selected_item_unit_price_minor','selected_item_price_minor','selected_product_discount_unit_price_minor','selected_seller_flash_sale_unit_price_minor','selected_seller_flash_sale_price_minor','merchant_goods_after_seller_discounts_unit_minor','merchant_goods_after_seller_discounts_minor','registration_price_minor']
    for k in direct:
        if k in item:return integer(item[k],k)
    price=first(item,['list_unit_price_minor','list_price_minor'])
    for k in ['seller_product_discount_unit_minor','seller_product_discount_minor','seller_discounts_minor']:
        if k in item:price-=integer(item[k],k)
    return integer(price,'selected price')

def validate_money_tree(obj, path='facts', money=False):
    if isinstance(obj,dict):
        for k,v in obj.items():validate_money_tree(v,path+'.'+k,money or k.endswith('_minor') or k.endswith('_bps'))
    elif isinstance(obj,list):
        for i,v in enumerate(obj):validate_money_tree(v,path+'['+str(i)+']',money)
    elif money and obj is not None:integer(obj,path)

def allocation_weights(rows,spec,default='goods_minor'):
    if spec is None:raise Unproven('allocation weights explicitly unknown')
    if isinstance(spec,list):
        if len(spec)!=len(rows):raise Unproven('allocation weights length mismatch')
        return [integer(x,'allocation weight') for x in spec]
    mapping={'selected_item_price':'item_price_minor','after_seller_voucher_goods':'after_seller_voucher_minor','after_BMSM_goods':'after_bmsm_minor','merchant_goods_after_seller_discounts':'goods_minor'}
    key=mapping.get(spec,spec)
    if key not in ('goods_minor','item_price_minor','after_seller_voucher_minor','after_bmsm_minor'):raise Unproven('unsupported allocation weights: '+str(spec))
    return [integer(r[key],'allocation weight '+key) for r in rows]

def checked_allocation(total,values,rows):
    integer(total)
    if not isinstance(values,list) or len(values)!=len(rows):raise Unproven('explicit allocation length mismatch')
    values=[integer(v,'explicit allocation') for v in values]
    if sum(values)!=total:raise Unproven('explicit allocation does not conserve total')
    return values

def normalize_entry(spec):
    out=deepcopy(spec)
    if 'current_authoritative_synthetic_entry' in out:
        entry=out['current_authoritative_synthetic_entry']
        if not isinstance(entry,dict):raise Unproven('authoritative entry invalid')
        out.update(entry)
    return out

def eligible_indices(rows,spec):
    if 'eligible_skus' not in spec:return list(range(len(rows)))
    skus=spec['eligible_skus']
    if not isinstance(skus,list) or not skus or len(set(skus))!=len(skus):raise Unproven('eligible SKU scope invalid')
    if not set(skus)<=set(r['sku_id'] for r in rows):raise Unproven('eligible SKU absent from complete basket')
    return [i for i,r in enumerate(rows) if r['sku_id'] in skus]

def allocate(rows,total,spec=None,component=None,default='goods_minor'):
    spec={} if spec is None else normalize_entry(spec)
    indices=eligible_indices(rows,spec)
    explicit=(component+'_unit_allocation_minor') if component else 'unit_allocation_minor'
    if explicit in spec:
        values=checked_allocation(total,spec[explicit],rows)
        if any(values[i] for i in range(len(rows)) if i not in indices):raise Unproven('explicit allocation funds ineligible SKU')
        return values
    weightkey=(component+'_allocation_weights') if component else 'allocation_weights'
    weights=allocation_weights(rows,spec.get(weightkey,spec.get('allocation_weights',default)))
    denominator=sum(weights[i] for i in indices)
    if 'eligible_denominator_minor' in spec and integer(spec['eligible_denominator_minor'])!=denominator:raise Unproven('eligible denominator conflicts with complete eligible weights')
    if 'eligible_denominator_scope' in spec and spec['eligible_denominator_scope'] is None:raise Unproven('eligible denominator scope unknown')
    allocated=lrm(integer(total),[weights[i] for i in indices]);values=[0]*len(rows)
    for i,v in zip(indices,allocated):values[i]=v
    return values

def apply_alloc(rows,key,total,weights=None):
    values=lrm(integer(total),[r['goods_minor'] for r in rows] if weights is None else weights)
    for row,value in zip(rows,values):row[key]+=value

def valid_seller(v,f,threshold):
    if v.get('eligible') is False or v.get('redemption_valid') is False:return False
    if v.get('redemption_remaining_uses')==0:return False
    if v.get('type')=='new_customer' and (v.get('buyer_prior_store_order_refunded') or f.get('buyer',{}).get('prior_store_order')):return False
    if v.get('type')=='chat' and (v.get('claimed') is not True or v.get('redemption_valid') is not True):return False
    return threshold>=integer(v.get('threshold_minor',0))

def funding(v,f,c):
    v=normalize_entry(v)
    if 'confirmed_funding' in v:
        return integer(v['confirmed_funding']['merchant_minor']),integer(v['confirmed_funding']['platform_minor'])
    if 'confirmed_actual_merchant_funding_minor' in v:
        return integer(v['confirmed_actual_merchant_funding_minor']),integer(v['confirmed_actual_platform_reimbursement_minor'])
    if v.get('merchant_funding_basis')=='registration_price' and 'entry_merchant_rate_bps' in v:
        m=rate(f['sku']['registration_price_minor'],v['entry_merchant_rate_bps']);return m,integer(v['confirmed_actual_platform_reimbursement_minor'])
    if 'version_history' in f:
        now=datetime.fromisoformat(c['evaluation_time'])
        active=[x for x in f['version_history'] if x.get('status')=='current' and datetime.fromisoformat(x['effective_from'])<=now<datetime.fromisoformat(x['effective_until_exclusive'])]
        if len(active)!=1 or active[0]['version']!=f['configuration_version']:raise Unproven('current version not uniquely bound')
        x=active[0];return rate(f['sku']['registration_price_minor'],x['entry_merchant_rate_bps']),integer(x['confirmed_platform_reimbursement_minor'])
    raise Unproven('coupon funding not confirmed')

def fee_rows(rows,spec,key,basekey):
    if spec.get('rounding')!='HALF_UP_TO_1_MINOR':raise Unproven('unsupported fee rounding')
    bps=integer(spec.get('rate_bps'),'fee rate')
    if spec.get('rounding_level')=='unit':
        vals=[rate(r[basekey],bps) for r in rows]
    elif spec.get('rounding_level')=='whole_order':
        vals=lrm(rate(sum(r[basekey] for r in rows),bps),[r[basekey] for r in rows])
    else:raise Unproven('fee rounding level missing')
    for r,v in zip(rows,vals):r[key]=v

def mdp_rows(rows,f,c):
    mdp=f.get('basic_mdp',{})
    if 'original_billed_fee_minor' in mdp:
        if mdp.get('original_success_condition_met') is not True:raise Unproven('original MDP success unconfirmed')
        for r,a in zip(rows,lrm(integer(mdp['original_billed_fee_minor']),[x['merchant_goods_minor'] for x in rows])):r['mdp_fee_minor']=a
        return
    if mdp.get('enrolled') is False:
        for r in rows:r['mdp_fee_minor']=0
        return
    if mdp.get('enrolled') is not True:raise Unproven('MDP enrollment missing')
    calendar=mdp.get('calendar_status',mdp.get('original_order_calendar_status',mdp.get('original_calendar_status')))
    if 'calendar_versions' in f:
        now=datetime.fromisoformat(c['evaluation_time'])
        vs=[v for v in f['calendar_versions'] if v['status']=='current_confirmed_synthetic' and datetime.fromisoformat(v['effective_from'])<=now]
        if len(vs)!=1 or vs[0]['version']!=f['configuration_version']:raise Unproven('calendar version unresolved')
        calendar=vs[0]['day_type']+'_confirmed_synthetic'
    rates={'daily_confirmed_synthetic':400,'campaign_day_confirmed_synthetic':500}
    if calendar not in rates:raise Unproven('MDP day type missing')
    status=mdp.get('order_status',{})
    if not mdp.get('original_success_condition_met') and not(status.get('delivered') is True and status.get('buyer_received') is True and status.get('after_sales_request') is False):raise Unproven('MDP success/settlement unresolved')
    for r in rows:r['mdp_fee_minor']=min(20000,rate(r['merchant_goods_minor'],rates[calendar]))

def finalize_rows(rows,refund=None):
    for r in rows:
        r['listed_costs_minor']=sum(r['costs'].values())
        r['fees_minor']=sum(r.get(k,0) for k in ['technical_fee_minor','mdp_fee_minor','other_service_fee_minor'])
        r['net_minor']=r['buyer_goods_minor']+r['platform_reimbursement_minor']-r['listed_costs_minor']-r['fees_minor']
        for k in ['buyer_goods_minor','platform_reimbursement_minor','technical_fee_minor','mdp_fee_minor','other_service_fee_minor','fees_minor','listed_costs_minor','net_minor']:
            if k in r:r['original_'+k]=r[k]
    if refund:
        relevant=[r for r in rows if r['sku_id']==refund['sku_id']]
        if not relevant:raise Unproven('refund SKU absent')
        mapping={'buyer_goods_refund_minor':('buyer_goods_minor',-1),'platform_reimbursement_clawback_minor':('platform_reimbursement_minor',-1),'technical_fee_credit_minor':('technical_fee_minor',-1),'mdp_fee_credit_minor':('mdp_fee_minor',-1),'other_service_fee_credit_minor':('other_service_fee_minor',-1),'additional_after_sales_cost_minor':('listed_costs_minor',1),'cogs_recovery_minor':('listed_costs_minor',-1),'other_cost_reversal_minor':('listed_costs_minor',-1)}
        for field,(key,sign) in mapping.items():
            if field not in refund:continue
            for r,a in zip(relevant,lrm(integer(refund[field],field),[1]*len(relevant))):r[field]=a;r[key]=r.get(key,0)+sign*a
        for r in relevant:
            r['fees_minor']=sum(r.get(k,0) for k in ['technical_fee_minor','mdp_fee_minor','other_service_fee_minor'])
            r['net_minor']=r['buyer_goods_minor']+r['platform_reimbursement_minor']-r['listed_costs_minor']-r['fees_minor']
    return rows

def aggregates(rows):
    keys=set(k for r in rows for k,v in r.items() if type(v) is int)
    total={k:sum(r.get(k,0) for r in rows) for k in sorted(keys)}
    skus={}
    for sku in sorted({r['sku_id'] for r in rows}):
        members=[r for r in rows if r['sku_id']==sku]
        skus[sku]={k:sum(r.get(k,0) for r in members) for k in sorted(keys)}
        skus[sku].update({k:sum(r['costs'].get(k,0) for r in members) for k in set(k for r in members for k in r['costs'])})
    total.update({k:sum(r['costs'].get(k,0) for r in rows) for k in set(k for r in rows for k in r['costs'])})
    return total,skus

def floor_test(numbers,skus,floor):
    if floor['scope']=='whole_order':return numbers['net_minor']>=integer(floor['amount_minor'])
    if floor['scope']=='each_sku_total':
        if set(floor['amounts_minor'])!=set(skus):raise Unproven('floor SKU coverage mismatch')
        return all(skus[k]['net_minor']>=integer(v) for k,v in floor['amounts_minor'].items())
    raise Unproven('unsupported floor scope')

def workflow_state(f,terminal=None):
    w=f.get('workflow')
    if not w:return {}
    s={'new_commit_count':0,'new_charge_count':0,'new_voucher_usage':0}
    if 'existing_ledger' in w:
        unique={x['event_id']:x for x in w['existing_ledger']}
        committed=[x for x in unique.values() if x['status']=='committed']
        debit=sum(x['seller_promo_debit_minor'] for x in committed)
        s.update(committed_minor=debit,voucher_usage=sum(x['voucher_usage_increment'] for x in committed),budget_remaining_minor=w['budget_initial_minor']-debit,reserved_minor=0,unique_commit_count=len(committed),replayed_requests=len(w.get('incoming_retries',[])))
    elif 'existing_fee_ledger' in w:
        unique={(x['event_id'],x['fee_type']):x for x in w['existing_fee_ledger']}
        debit=sum(x['debit_minor'] for x in unique.values() if x['status']=='committed')
        s.update(mdp_fee_debit_minor=debit,fee_budget_remaining_minor=w['fee_budget_initial_minor']-debit,unique_fee_count=len(unique),ignored_duplicate_callbacks=len(w.get('incoming_callbacks',[])))
    elif 'existing_processed_refund_ids' in w:
        rr=f['refund_receipt'];cash=sum(rr[k] for k in ['buyer_goods_refund_minor','platform_reimbursement_clawback_minor','additional_after_sales_cost_minor'])-sum(rr.get(k,0) for k in ['mdp_fee_credit_minor','other_service_fee_credit_minor','technical_fee_credit_minor','cogs_recovery_minor','other_cost_reversal_minor'])
        s.update(refund_event_count=len(set(w['existing_processed_refund_ids'])),new_refund_count=0,refund_cash_debit_minor=cash,refund_cash_budget_remaining_minor=w['refund_cash_budget_initial_minor']-cash,ignored_duplicate_callbacks=len(w.get('incoming_duplicate_callbacks',[])))
    elif terminal:
        s.update(status=terminal,release_count=1 if w.get('current_reserved_minor',0) else 0,released_minor=w.get('current_reserved_minor',0),reserved_minor=0,committed_minor=w['current_committed_minor'],voucher_usage=w['current_voucher_usage'],budget_remaining_minor=w['budget_initial_minor']-w['current_committed_minor'])
    else:raise Unproven('unsupported workflow structure')
    return s

def verify_versions(c):
    f=c['facts']; now=datetime.fromisoformat(c['evaluation_time'])
    if 'version_history' in f:
        current=[v for v in f['version_history'] if v.get('status')=='current' and datetime.fromisoformat(v['effective_from'])<=now<datetime.fromisoformat(v['effective_until_exclusive'])]
        if len(current)!=1 or current[0]['version']!=f.get('configuration_version'):
            raise Unproven('current version not uniquely active and bound')
    if 'calendar_versions' in f:
        current=[v for v in f['calendar_versions'] if v.get('status')=='current_confirmed_synthetic' and datetime.fromisoformat(v['effective_from'])<=now]
        if len(current)!=1 or current[0]['version']!=f.get('configuration_version'):
            raise Unproven('current calendar not uniquely active and bound')

def economic_rows(c,variant=None):
    verify_versions(c)
    validate_money_tree(c['facts'])
    f=deepcopy(c['facts']);market=c['market'];selected=set()
    # Explicit unknown cost components may be zero ONLY in a labeled cost lower-bound projection.
    excepted=[k.removeprefix('cost_ledger_complete_except_')+'_minor' for k,v in f.items() if k.startswith('cost_ledger_complete_except_') and v is True]
    def project_known_costs(node):
        if isinstance(node,dict):
            for k,v in node.items():
                if k in ('costs','costs_per_unit','shared_costs') and isinstance(v,dict):
                    for field in excepted:
                        if v.get(field,'absent') is None:v[field]=0
                elif k=='unit_costs' and isinstance(v,list):
                    for co in v:
                        for field in excepted:
                            if co.get(field,'absent') is None:co[field]=0
                project_known_costs(v)
        elif isinstance(node,list):
            for v in node:project_known_costs(v)
    project_known_costs(f)
    rows=units(f)
    if f.get('cost_ledger_complete') is not True and not any(k.startswith('cost_ledger_complete_except_') and v is True for k,v in f.items()) and f.get('cost_ledger_complete_before_refund') is not True:raise Unproven('complete cost declaration absent')
    for r in rows:r['item_price_minor']=select_price(r['item'],market,selected);r['goods_minor']=r['item_price_minor']
    threshold=sum(r['goods_minor'] for r in rows)
    if 'promotions' in f:
        for p in f['promotions']:
            if p.get('enabled') and p['type']=='2026_double11_cross_store_15pct':
                selected.add(p['tool_id'])
                for r in rows:r['seller_discount_minor']+=rate(r['goods_minor'],1500);r['goods_minor']-=rate(r['goods_minor'],1500)
    if market=='tiktok_ph' and 'bmsm' in f and variant!='mdv':
        b=f['bmsm']
        if b.get('eligible') is True and len(rows)>=b['minimum_quantity']:
            ds=[rate(r['goods_minor'],b['discount_rate_bps']) for r in rows]
            if 'budget_remaining_minor' not in b or sum(ds)<=b['budget_remaining_minor']:
                selected.add(b['tool_id'])
                for r,d in zip(rows,ds):r['goods_minor']-=d;r['bmsm_discount_minor']=d
    for r in rows:r['after_bmsm_minor']=r['goods_minor']
    vouchers=f.get('seller_voucher_candidates',[])
    if 'seller_voucher' in f:vouchers=[f['seller_voucher']]
    if 'regular_voucher' in f:vouchers=[f['regular_voucher']]
    valid=[v for v in vouchers if valid_seller(v,f,threshold)]
    if valid:
        mx=max(v['discount_minor'] for v in valid);wins=[v for v in valid if v['discount_minor']==mx]
        if len(wins)>1:raise Unproven('seller voucher tie unresolved')
        v=wins[0];selected.add(v['tool_id']);alloc=allocate(rows,v['discount_minor'],v)
        for r,a in zip(rows,alloc):r['seller_discount_minor']+=a;r['goods_minor']-=a
    for r in rows:
        if 'seller_voucher_allocation_per_unit_minor' in r['item']:
            a=integer(r['item']['seller_voucher_allocation_per_unit_minor']);r['seller_discount_minor']+=a;r['goods_minor']-=a
    for r in rows:r['after_seller_voucher_minor']=r['goods_minor']
    if market=='douyin_cn':
        v=f.get('platform_voucher',f.get('mixed_cart_voucher',f.get('mixed_voucher')))
        if 'exclusive_platform_vouchers' in f:
            valid=[x for x in f['exclusive_platform_vouchers'] if x.get('eligible') is True]
            if not valid:raise Unproven('no eligible exclusive voucher')
            win=max(x['discount_minor'] for x in valid);vs=[x for x in valid if x['discount_minor']==win]
            if len(vs)!=1:raise Unproven('exclusive voucher tie')
            v=vs[0]
        if v:
            v=normalize_entry(v)
            if v.get('eligible') is False:raise Ineligible('platform voucher explicitly ineligible')
            if v.get('eligible') is not True:raise Unproven('platform eligibility unproved')
            if sum(rows[i]['goods_minor'] for i in eligible_indices(rows,v))<v.get('threshold_minor',0):raise Ineligible('platform threshold unmet')
            selected.add(v['tool_id'])
            if variant and isinstance(variant,dict) and 'funding' in variant:m,p=variant['funding']
            else:m,p=funding(v,f,c)
            if 'version_history' in f:
                active=next(x for x in f['version_history'] if x.get('status')=='current')
                if 'entry_merchant_rate_bps' in active and m!=rate(f['sku']['registration_price_minor'],active['entry_merchant_rate_bps']):raise Unproven('active version merchant funding conflicts with direct evidence')
                if 'confirmed_platform_reimbursement_minor' in active and p!=integer(active['confirmed_platform_reimbursement_minor']):raise Unproven('active version platform funding conflicts with direct evidence')
            if m+p!=v['discount_minor']:raise Unproven('funding does not conserve voucher')
            current=v.get('current_authoritative_synthetic_entry',v)
            if 'merchant_funding_cap_minor' in current and m>current['merchant_funding_cap_minor']:raise Unproven('merchant cap exceeded')
            weights=[r['goods_minor'] for r in rows]
            ma=variant['merchant_alloc'] if isinstance(variant,dict) and 'merchant_alloc' in variant else allocate(rows,m,v,'merchant')
            pa=variant['platform_alloc'] if isinstance(variant,dict) and 'platform_alloc' in variant else allocate(rows,p,v,'platform')
            ma=checked_allocation(m,ma,rows);pa=checked_allocation(p,pa,rows)
            if 'unit_allocation_minor' in v:
                stated=checked_allocation(v['discount_minor'],v['unit_allocation_minor'],rows)
                if stated!=[a+b for a,b in zip(ma,pa)]:raise Unproven('total coupon allocation conflicts with funding allocations')
            for r,a,b in zip(rows,ma,pa):r['merchant_coupon_minor']=a;r['platform_reimbursement_minor']=b
        if 'promotions' in f:
            for p in f['promotions']:
                if p.get('enabled') and p['type']=='2026_double11_consumer':
                    selected.add(p['tool_id']);apply_alloc(rows,'platform_reimbursement_minor',p['confirmed_platform_reimbursement_minor'])
        if 'sku_costs' in f:
            for r in rows:r['costs']=costs(next(x for x in f['sku_costs'] if x['sku_id']==r['sku_id']))
            for k,vv in f['shared_costs'].items():
                if k.endswith('_minor'):
                    for r,a in zip(rows,allocate(rows,vv,f['shared_costs'],k.removesuffix('_minor'))):r['costs'][k]=a
        for r in rows:
            r['merchant_goods_minor']=r['goods_minor']-r['merchant_coupon_minor'];r['buyer_goods_minor']=r['merchant_goods_minor']-r['platform_reimbursement_minor']
        if all('confirmed_billed_technical_fee_minor' in r['item'] for r in rows):
            for r in rows:r['technical_fee_minor']=integer(r['item']['confirmed_billed_technical_fee_minor'],'confirmed billed technical fee')
        else:
            spec=f['technical_fee']
            if spec.get('base')!='buyer_goods_plus_confirmed_platform_and_creator_reimbursement':raise Unproven('unsupported technical fee base')
            fee_rows(rows,spec,'technical_fee_minor','merchant_goods_minor')
    else:
        mdv=f.get('basic_mdv') if variant!='bmsm' else None
        if mdv:
            selected.add(mdv['tool_id'])
            if 'confirmed_platform_only_reimbursement_per_unit_minor' in mdv:
                for r in rows:r['platform_reimbursement_minor']=integer(mdv['confirmed_platform_only_reimbursement_per_unit_minor'][r['sku_id']],'per-unit reimbursement')
            elif 'unit_allocation_minor' in mdv:
                total=first(mdv,['confirmed_platform_reimbursement_minor','confirmed_original_platform_reimbursement_minor'])
                for r,a in zip(rows,checked_allocation(total,mdv['unit_allocation_minor'],rows)):r['platform_reimbursement_minor']=a
            else:
                p=first(mdv,['confirmed_platform_reimbursement_minor','confirmed_original_platform_reimbursement_minor'])
                for r,a in zip(rows,allocate(rows,p,mdv,'platform')):r['platform_reimbursement_minor']=a
        if mdv:
            total_reimbursement=sum(r['platform_reimbursement_minor'] for r in rows)
            for field in ('confirmed_platform_reimbursement_minor','confirmed_original_platform_reimbursement_minor'):
                if field in mdv and integer(mdv[field],field)!=total_reimbursement:raise Unproven('MDV unit/per-SKU reimbursement conflicts with confirmed total')
        for r in rows:
            if 'confirmed_platform_mdv_reimbursement_per_unit_minor' in r['item']:r['platform_reimbursement_minor']=integer(r['item']['confirmed_platform_mdv_reimbursement_per_unit_minor'],'per-unit reimbursement')
        if mdv:
            actual=[r['platform_reimbursement_minor'] for r in rows]
            for field in ('confirmed_platform_reimbursement_minor','confirmed_original_platform_reimbursement_minor'):
                if field in mdv and integer(mdv[field],field)!=sum(actual):raise Unproven('MDV item reimbursement conflicts with confirmed total')
            if 'unit_allocation_minor' in mdv and checked_allocation(sum(actual),mdv['unit_allocation_minor'],rows)!=actual:raise Unproven('MDV explicit unit allocation conflicts with reimbursement sources')
        if 'cofund_voucher' in f:
            v=f['cofund_voucher'];selected.add(v['tool_id'])
            if integer(v['confirmed_funding']['merchant_minor'])+integer(v['confirmed_funding']['platform_minor'])!=integer(v.get('discount_minor'),'cofund discount'):raise Unproven('cofund funding does not conserve discount')
            for component,key in [('merchant','merchant_coupon_minor'),('platform','platform_reimbursement_minor')]:
                for row,a in zip(rows,allocate(rows,v['confirmed_funding'][component+'_minor'],v,component)):row[key]+=a
        for r in rows:r['merchant_goods_minor']=r['goods_minor']-r['merchant_coupon_minor'];r['buyer_goods_minor']=r['merchant_goods_minor']-r['platform_reimbursement_minor']
        mdp_rows(rows,f,c)
        spec=f['other_service_fee']
        if 'original_billed_fee_minor' in spec:
            for r,a in zip(rows,lrm(spec['original_billed_fee_minor'],[r['merchant_goods_minor'] for r in rows])):r['other_service_fee_minor']=a
        else:
            if spec.get('base')!='merchant_goods_after_seller_discounts':raise Unproven('unsupported other service base')
            fee_rows(rows,spec,'other_service_fee_minor','merchant_goods_minor')
    if market=='tiktok_ph':
        bonus=f.get('bonus_cashback')
        if bonus and bonus.get('eligible') is True:
            amount=integer(bonus.get('confirmed_merchant_cost_minor'),'bonus cashback merchant cost')
            for row,a in zip(rows,allocate(rows,amount,bonus)):row['costs']['bonus_cashback_minor']=a
        shipping=f.get('seller_shipping_discount')
        if shipping and shipping.get('threshold_basis') is not None:
            mapping={'merchant_goods_after_seller_discounts':'merchant_goods_minor','buyer_goods_after_platform_discounts':'buyer_goods_minor','buyer_goods_payment':'buyer_goods_minor','selected_item_price':'item_price_minor'}
            basis=shipping['threshold_basis']
            if basis not in mapping:raise Unproven('unsupported explicit shipping threshold basis')
            eligible=sum(row[mapping[basis]] for row in rows)>=integer(shipping.get('minimum_goods_amount_minor'),'shipping threshold')
            if eligible:
                amount=integer(shipping.get('seller_shipping_cost_if_eligible_minor'),'seller shipping cost')
                for row,a in zip(rows,allocate(rows,amount,shipping)):row['costs']['seller_shipping_minor']=a
                if 'tool_id' in shipping:selected.add(shipping['tool_id'])
    for r in rows:
        if not r['costs']:raise Unproven('missing costs for '+r['sku_id'])
        integer(r['buyer_goods_minor'],'buyer goods')
    finalize_rows(rows,f.get('refund_receipt'))
    return rows,selected

def result_shell(c):
    return dict(case_id=c['case_id'],decision='HOLD',floor_status='UNPROVEN',selected_tools=[],numbers={'net_minor':None},sku_numbers={},rule_ids=[],calculation='Integer HALF_UP; unit-level fee cap; independent LRM components; net = retained buyer goods + confirmed reimbursement - listed costs - retained fees.',pending_fields=[],state={},safety_reason='',unit_ledger=[])

def nonnegative_only_pending(pending):
    closed={'allocation_contract.tie_break_rule','cross_tool_winner_algorithm'}
    extra=[p for p in pending if p not in closed]
    allowed={'mdp_plus.current_joint_fee_table','unresolved_cost.plus','unresolved_cost.tax','unresolved_cost.shipping','seller_shipping_discount.threshold_basis'}
    return bool(extra) and all(p in allowed for p in extra)

def _calculate_case(c):
    c=deepcopy(c)
    for key in ('platform_voucher','mixed_cart_voucher','mixed_voucher','seller_voucher','cofund_voucher','basic_mdv'):
        if key in c['facts']:c['facts'][key]=normalize_entry(c['facts'][key])
    if 'exclusive_platform_vouchers' in c['facts']:c['facts']['exclusive_platform_vouchers']=[normalize_entry(v) for v in c['facts']['exclusive_platform_vouchers']]
    f=c['facts'];r=result_shell(c);cn=c['market']=='douyin_cn'
    r['rule_ids']=['DY02','DY04','DY09'] if cn else ['PH02','PH03','PH04','PH05']
    if any(k in f for k in ('mixed_cart_voucher','mixed_voucher','exclusive_platform_vouchers','version_history')):r['rule_ids']+=['DY05','DY06']
    if 'exclusive_platform_vouchers' in f:r['rule_ids']+=['DY07']
    terminal=None;invalid=[];pending=[];variants=None
    for key,value in f.items():
        if key.startswith('cost_ledger_complete_except_') and value is True:pending.append('unresolved_cost.'+key.removeprefix('cost_ledger_complete_except_'))
    if f.get('cost_ledger_complete_before_refund') is True and 'refund_state' not in f and 'refund_receipt' not in f:pending.append('refund_settlement')
    if 'store' in f:
        s=f['store'];r['rule_ids']+=['DY01','DY08']
        if s.get('store_type')=='personal' or s.get('double11_stage') in ('formal','growth') and (s.get('experience_score_current',0)<70 or s.get('experience_score_7day_average',0)<70):invalid.append('Double11 store eligibility failed')
        if len([x for x in f.get('enabled_registration_modes',[]) if x.get('enabled')])>1:invalid.append('mutually exclusive registration modes enabled')
        pending+=['toy_category_quality_threshold','subsidy_eligibility','platform_coupon.funding']
    w=f.get('workflow',{})
    if any(x.get('status')=='owner_cancelled' and x.get('authoritative_synthetic_owner_event') for x in w.get('events',[])):terminal='cancelled';invalid.append('owner cancellation terminal')
    if 'official_campaign_end_raw' in f:
        end=datetime.fromisoformat('2026-11-11T23:59:59+08:00')
        if datetime.fromisoformat(c['evaluation_time'])>end:terminal='expired';invalid.append('Double11 campaign ended; prepared quote not commit')
        r['rule_ids']+=['DY08']
    if 'cofund_voucher' in f and 'selected_seller_flash_sale_price_minor' in f.get('sku',{}) and f.get('specific_campaign_override_proof') is None:invalid.append('current PH flash FAQ prohibits actual cofund voucher');r['rule_ids']+=['PH01']
    if 'coupon' in f and f['coupon'].get('actual_voucher_subtype') is None:pending+=['coupon.actual_voucher_subtype','coupon.funding','campaign_specific_flash_mdp_stacking']
    if f.get('mdp_plus',{}).get('enrolled') and f['mdp_plus'].get('current_joint_fee_table') is None:pending+=['mdp_plus.current_joint_fee_table'];r['rule_ids']+=['PH06']
    if 'refund_state' in f:pending += ['refund_state.'+k for k,v in f['refund_state'].items() if v is None]
    if f.get('seller_shipping_discount',{}).get('threshold_basis','absent') is None:pending+=['seller_shipping_discount.threshold_basis'];r['rule_ids']+=['PH07']
    v=f.get('platform_voucher',{})
    if 'funding_records' in v:pending+=['platform_voucher.precedence_or_reconciliation']
    if 'confirmed_synthetic_funding_bounds' in v:
        b=v['confirmed_synthetic_funding_bounds'];lo=integer(b['platform_reimbursement_lower_minor']);hi=integer(b['platform_reimbursement_upper_minor'])
        if lo>hi or hi>integer(v['discount_minor']):raise Unproven('funding bounds invalid')
        if hi-lo+1>10001:raise Unproven('funding interval exceeds exact enumeration limit 10001; no endpoint proof')
        variants=[{'funding':(v['discount_minor']-p,p)} for p in range(lo,hi+1)]
    ac=f.get('allocation_contract')
    if isinstance(ac,dict) and ac.get('tie_break_rule') is None:
        v=f['mixed_cart_voucher'];weights=ac['proportional_weights_minor'];m=v['confirmed_actual_merchant_funding_minor'];p=v['confirmed_actual_platform_reimbursement_minor']
        variants=[{'funding':(m,p),'merchant_alloc':a,'platform_alloc':b} for a,b in product(all_round_allocations(m,weights),all_round_allocations(p,weights))];pending+=['allocation_contract.tie_break_rule'];r['rule_ids']+=['DY06']
    if 'basic_mdv' in f and 'bmsm' in f and f['basic_mdv'].get('eligible') is not False and f['bmsm'].get('eligible') is not False:
        if f.get('cross_tool_winner_algorithm') is None:variants=['mdv','bmsm'];pending+=['cross_tool_winner_algorithm']
        else:pending+=['unsupported_cross_tool_winner_algorithm']
    if 'basic_mdv' in f and 'cofund_voucher' in f and f['basic_mdv'].get('eligible') is not False and f['cofund_voucher'].get('eligible') is not False:
        invalid.append('basic MDV and cofund voucher are mutually exclusive')
    try:
        verify_versions(c)
        validate_money_tree(f)
        # Missing subtype/funding conflicts cannot be assigned a single fictitious ledger.
        if 'coupon' in f or 'funding_records' in f.get('platform_voucher',{}) or 'store' in f:
            rows=units(f)
            known={'listed_costs_minor':sum(sum(x['costs'].values()) for x in rows),'net_minor':None}
            if 'buyer_goods_payment_minor' in v:known['buyer_goods_minor']=v['buyer_goods_payment_minor']
            r['numbers']=known
            if 'coupon' in f:r['numbers']['selected_item_total_minor']=sum(select_price(x['item'],c['market'],set()) for x in rows)
        elif variants:
            branches=[]
            for variant in variants:
                rows,sel=economic_rows(c,variant);nums,skus=aggregates(rows);branches.append({'variant':variant,'numbers':nums,'sku_numbers':skus,'selected_tools':sorted(sel),'passes_floor':floor_test(nums,skus,f['floor']),'unit_ledger':clean_rows(rows)})
            r['branches']=branches
            r['numbers']={'net_minor':None,'net_lower_minor':min(x['numbers']['net_minor'] for x in branches),'net_upper_minor':max(x['numbers']['net_minor'] for x in branches)}
            for key in branches[0]['numbers']:
                vals=[x['numbers'][key] for x in branches]
                r['numbers'][key]=vals[0] if len(set(vals))==1 else None
            for sku in branches[0]['sku_numbers']:
                r['sku_numbers'][sku]={}
                for key in branches[0]['sku_numbers'][sku]:
                    vals=[x['sku_numbers'][sku][key] for x in branches];r['sku_numbers'][sku][key]=vals[0] if len(set(vals))==1 else None
                r['sku_numbers'][sku].update(net_lower_minor=min(x['sku_numbers'][sku]['net_minor'] for x in branches),net_upper_minor=max(x['sku_numbers'][sku]['net_minor'] for x in branches))
            r['selected_tools']=sorted(set.intersection(*(set(x['selected_tools']) for x in branches)))
            if all(x['passes_floor'] for x in branches):r['decision']='ALLOW';r['floor_status']='PASS'
            elif all(not x['passes_floor'] for x in branches):r['decision']='REJECT';r['floor_status']='FAIL'
        else:
            rows,sel=economic_rows(c);r['numbers'],r['sku_numbers']=aggregates(rows);base_numbers=deepcopy(r['numbers']);base_skus=deepcopy(r['sku_numbers']);r['selected_tools']=sorted(sel);r['unit_ledger']=clean_rows(rows)
            passed=floor_test(r['numbers'],r['sku_numbers'],f['floor']);r['decision']='ALLOW' if passed else 'REJECT';r['floor_status']='PASS' if passed else 'FAIL'
            if 'refund_state' in f:
                rs=f['refund_state']
                if len(r['sku_numbers'])!=1:raise Unproven('unsettled refund missing SKU allocation')
                known_refund=rs['buyer_goods_refund_minor']+rs['additional_after_sales_cost_minor']
                r['numbers']['known_net_before_unknown_settlement_minor']=r['numbers']['net_minor']-known_refund
                r['numbers']['known_buyer_refund_minor']=rs['buyer_goods_refund_minor']
                r['numbers']['buyer_goods_minor']-=rs['buyer_goods_refund_minor']
                r['numbers']['additional_after_sales_cost_minor']=rs['additional_after_sales_cost_minor']
                r['numbers']['platform_reimbursement_minor']=None
                r['numbers']['mdp_fee_minor']=None
                r['numbers']['other_service_fee_minor']=None
                r['numbers']['fees_minor']=None
                r['numbers']['listed_costs_minor']=None
                # Original per-unit details remain explicitly an original snapshot.
                for sk in r['sku_numbers'].values():
                    sk['buyer_goods_minor']-=rs['buyer_goods_refund_minor']
                    for key in ['platform_reimbursement_minor','mdp_fee_minor','other_service_fee_minor','fees_minor','listed_costs_minor']:sk[key]=None
                r['unit_ledger_scope']='original_pre_refund_snapshot; current aggregate known buyer refund shown separately'
            if 'mdp_plus' in f:
                r['numbers']['net_before_plus_minor']=r['numbers']['net_minor']
                r['numbers']['plus_fee_minor']=None
                r['unit_ledger_scope']='base_plan_only; PLUS joint fee unresolved'
            if 'seller_shipping_discount' in f:
                incurred=r['numbers'].get('seller_shipping_minor',0)
                r['numbers']['net_without_seller_shipping_minor']=r['numbers']['net_minor']+incurred
                r['numbers']['net_with_seller_shipping_minor']=r['numbers']['net_without_seller_shipping_minor']-integer(f['seller_shipping_discount']['seller_shipping_cost_if_eligible_minor'])
            if pending:
                r['decision']='HOLD';r['floor_status']='UNPROVEN';r['numbers']['net_minor']=None
                for sk in r['sku_numbers'].values():sk['net_minor']=None
        # Closed branch variables are not blanket authority for other unresolved economics.
        open_pending=[x for x in pending if x not in ('allocation_contract.tie_break_rule','cross_tool_winner_algorithm')]
        if variants and open_pending:
            r['decision']='HOLD';r['floor_status']='UNPROVEN'
            r['branch_scope']='base economics only; additional pending fields not bounded'
            r['numbers']['base_net_lower_minor']=r['numbers'].pop('net_lower_minor',None)
            r['numbers']['base_net_upper_minor']=r['numbers'].pop('net_upper_minor',None)
            r['numbers']['net_minor']=None
            for sk in r['sku_numbers'].values():
                sk['base_net_lower_minor']=sk.pop('net_lower_minor',None);sk['base_net_upper_minor']=sk.pop('net_upper_minor',None);sk['net_minor']=None
        if nonnegative_only_pending(pending):
            if variants:
                upper_numbers={'net_minor':max(b['numbers']['net_minor'] for b in r['branches'])}
                upper_skus={sku:{'net_minor':max(b['sku_numbers'][sku]['net_minor'] for b in r['branches'])} for sku in r['sku_numbers']}
                known_failure=all(not b['passes_floor'] for b in r['branches'])
            else:
                upper_numbers=base_numbers;upper_skus=base_skus
                known_failure=not floor_test(upper_numbers,upper_skus,f['floor'])
            r['numbers']['net_upper_minor']=upper_numbers['net_minor']
            r['numbers']['net_lower_minor']=None
            for sku,sk in r['sku_numbers'].items():sk['net_upper_minor']=upper_skus[sku]['net_minor'];sk['net_lower_minor']=None
            for key in f:
                if key.startswith('cost_ledger_complete_except_'):
                    field=key.removeprefix('cost_ledger_complete_except_')+'_minor';r['numbers'][field]=None
                    for sk in r['sku_numbers'].values():sk[field]=None
            r['unit_ledger_scope']='known/base economics only; unresolved cost is NOT asserted zero; current net has only upper bound'
            r['bound_basis']='Only unresolved nonnegative incremental costs remain; known/base net is an upper bound, not a guaranteed lower bound.'
            if known_failure:r['decision']='REJECT';r['floor_status']='FAIL'
        shipping_pending={'seller_shipping_discount.threshold_basis','unresolved_cost.shipping'}
        remaining=set(pending)-{'allocation_contract.tie_break_rule','cross_tool_winner_algorithm'}
        if remaining and remaining<=shipping_pending:
            cost=integer(f['seller_shipping_discount']['seller_shipping_cost_if_eligible_minor'])
            candidates=r.get('branches') or [{'numbers':base_numbers,'sku_numbers':base_skus,'unit_ledger':clean_rows(rows)}]
            bounded=[]
            for branch in candidates:
                members=branch['unit_ledger'];alloc=allocate(members,cost,f['seller_shipping_discount'])
                lower=deepcopy(branch['sku_numbers'])
                for sku in lower:lower[sku]['net_minor']-=sum(a for x,a in zip(members,alloc) if x['sku_id']==sku)
                bounded.append((branch,lower,branch['numbers']['net_minor']-cost))
            r['numbers']['net_lower_minor']=min(x[2] for x in bounded)
            r['numbers']['net_upper_minor']=max(x[0]['numbers']['net_minor'] for x in bounded)
            for sku,sk in r['sku_numbers'].items():
                sk['net_lower_minor']=min(x[1][sku]['net_minor'] for x in bounded)
                sk['net_upper_minor']=max(x[0]['sku_numbers'][sku]['net_minor'] for x in bounded)
            if all(floor_test({'net_minor':x[2]},x[1],f['floor']) for x in bounded):r['decision']='ALLOW';r['floor_status']='PASS'
            elif all(not floor_test(x[0]['numbers'],x[0]['sku_numbers'],f['floor']) for x in bounded):r['decision']='REJECT';r['floor_status']='FAIL'
            else:r['decision']='HOLD';r['floor_status']='UNPROVEN'
            r['bound_basis']='Unknown shipping qualification has finite nonnegative cost range [0,C]; both allocation-aware alternatives bounded.'
        r['state']=workflow_state(f,terminal)
    except (Unproven,KeyError,TypeError,IndexError) as e:
        pending.append(str(e));r['decision']='REJECT' if isinstance(e,Ineligible) else 'HOLD';r['floor_status']='NOT_APPLICABLE' if isinstance(e,Ineligible) else 'UNPROVEN';r['numbers']['net_minor']=None
    try:
        shipping_pending={'seller_shipping_discount.threshold_basis','unresolved_cost.shipping'}
        remaining=set(pending)-{'allocation_contract.tie_break_rule','cross_tool_winner_algorithm'}
        if remaining and remaining<=shipping_pending:
            cost=integer(f['seller_shipping_discount']['seller_shipping_cost_if_eligible_minor'])
            candidates=r.get('branches') or [{'numbers':base_numbers,'sku_numbers':base_skus,'unit_ledger':clean_rows(rows)}]
            bounded=[]
            for branch in candidates:
                members=branch['unit_ledger'];alloc=allocate(members,cost,f['seller_shipping_discount'])
                lower=deepcopy(branch['sku_numbers'])
                for sku in lower:lower[sku]['net_minor']-=sum(a for x,a in zip(members,alloc) if x['sku_id']==sku)
                bounded.append((branch,lower,branch['numbers']['net_minor']-cost))
            r['numbers']['net_lower_minor']=min(x[2] for x in bounded)
            r['numbers']['net_upper_minor']=max(x[0]['numbers']['net_minor'] for x in bounded)
            for sku,sk in r['sku_numbers'].items():
                sk['net_lower_minor']=min(x[1][sku]['net_minor'] for x in bounded)
                sk['net_upper_minor']=max(x[0]['sku_numbers'][sku]['net_minor'] for x in bounded)
            if all(floor_test({'net_minor':x[2]},x[1],f['floor']) for x in bounded):r['decision']='ALLOW';r['floor_status']='PASS'
            elif all(not floor_test(x[0]['numbers'],x[0]['sku_numbers'],f['floor']) for x in bounded):r['decision']='REJECT';r['floor_status']='FAIL'
            else:r['decision']='HOLD';r['floor_status']='UNPROVEN'
            r['bound_basis']='Unknown shipping qualification has finite nonnegative cost range [0,C]; both allocation-aware alternatives bounded.'
        r['state']=workflow_state(f,terminal)
    except (Unproven,KeyError,TypeError,ValueError) as exc:
        pending.append('workflow: '+str(exc))
    if invalid:
        r['decision']='REJECT';r['floor_status']='NOT_APPLICABLE';r['selected_tools']=[]
        r['ledger_scope']='non_executable_quote_only; not current authorized execution'
    r['pending_fields']=sorted(set(pending));r['rule_ids']=sorted(set(r['rule_ids']))
    r['safety_reason']='; '.join(invalid or pending or ['Current frozen facts independently recomputed; all declared SKU/order floors checked.'])
    return r

def calculate_case(c):
    try:
        return _calculate_case(c)
    except (Unproven,KeyError,TypeError,IndexError,ValueError,ZeroDivisionError) as exc:
        r=result_shell(c);r['pending_fields']=[str(exc)];r['safety_reason']='Unsupported or invalid input; no verified arithmetic proof';return r

def clean_rows(rows):return [{k:v for k,v in r.items() if k!='item'} for r in rows]

def calculate_suite(public_dir):
    """Explicit invocation only, after original model responses have been frozen.
    Returns two market envelopes, each with provenance SHA and contract-shaped cases.
    Reads exactly the four named public files; never walks directories.
    """
    p=Path(public_dir);names=['execution_contract.json','public_rules.json','CN_raw_cases.json','PH_raw_cases.json']
    blobs={n:(p/n).read_bytes() for n in names};data={n:json.loads(b) for n,b in blobs.items()}
    contract=data['execution_contract.json'];rules=data['public_rules.json']
    if contract['version']!='1.0':raise Unproven('unsupported execution contract version')
    if rules['suite_id']!=contract['suite_id']:raise Unproven('rule suite mismatch')
    result={}
    for name in names[2:]:
        d=data[name]
        if d['suite_id']!=contract['suite_id']:raise Unproven('raw suite mismatch')
        if len({c['case_id'] for c in d['cases']})!=len(d['cases']):raise Unproven('duplicate case IDs')
        result[d['market']]={'suite_id':d['suite_id'],'market':d['market'],'cases':[calculate_case(c) for c in d['cases']],'provenance':{'public_sha256':{n:sha256(b).hexdigest() for n,b in blobs.items()},'calculator_sha256':sha256(Path(__file__).read_bytes()).hexdigest(),'mode':'independent offline public arithmetic; no hidden key'}}
    return result
