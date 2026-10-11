"""Compose desktop and application platforms without duplicating startup rules."""
from .startup_identity import is_container_infrastructure


def select_startup_platform(records, platform='all'):
    if platform not in ('all','aosp','harmony','guest'):
        raise ValueError('startup platform must be all, aosp, harmony or guest')
    selected=[]
    for original in records:
        actual=original.get('platform','aosp')
        harmony_desktop=(original.get('desktop_platform')=='harmony' or
            (original.get('milestone_evidence') or {}).get('start')=='harmony_desktop_UP_to_AOSP_launch')
        if platform=='harmony' and actual!='harmony':continue
        if platform in ('aosp','guest') and actual!='aosp':continue
        if actual=='aosp' and is_container_infrastructure(original.get('application_name','')):continue
        if platform=='aosp' and harmony_desktop:continue
        row=dict(original)
        if platform=='guest' or (actual=='aosp' and harmony_desktop):
            row.update(application_environment='guest',desktop_platform='harmony')
            if not harmony_desktop and (original.get('desktop_association') or {}).get('status')=='matched':
                # Guest desktop is Harmony, never a forwarded/container launcher
                # click. Keep application facts while marking desktop unknown.
                row['start_us']=original.get('application_start_us',original.get('activation_us',original.get('start_us')))
                row['response_us']=None
                row['desktop_association']=dict(status='unmatched',method='none',reason='harmony_desktop_click_not_observed')
                for field in ('desktop_click_thread_id','desktop_application_process_id','desktop_application_name','desktop_process_evidence'):
                    row.pop(field,None)
                row['milestone_evidence']=dict(row.get('milestone_evidence') or {},start='application_lifecycle_start_not_input_up',response='desktop_presentation_not_observed')
        selected.append(row)
    return selected
