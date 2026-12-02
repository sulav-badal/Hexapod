import copy
import http.client
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import server as app

class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.s=app.Service(self.tmp.name)
    def tearDown(self):
        self.s.close_device();self.tmp.cleanup()
    def demo(self):
        self.s.action({'action':'demo'})
    def command(self,verb,**args):
        return self.s.action(dict(action=verb,epoch=self.s.epoch,**args))
    def test_no_connection_at_start(self):
        self.assertIsNone(self.s.device)
        self.assertEqual(self.s.mode,'disconnected')
    def test_usb_open_and_install_require_power_off(self):
        for action in ('connect','install'):
            with self.assertRaises(app.Rejected):self.s.action({'action':action,'port':'/dev/cu.fake'})
        self.assertIsNone(self.s.device)
    def test_select_stops_and_disarms(self):
        self.demo();self.command('arm');self.command('jog',delta=5)
        self.command('select',id=5)
        self.assertFalse(self.s.state['armed']);self.assertTrue(self.s.state['off_confirmed'])
        self.assertEqual(self.s.state['current'],370)
        with self.assertRaises(app.Rejected):self.command('jog',delta=1)
    def test_stale_commands_cannot_restart_after_stop(self):
        self.demo();self.command('arm');old=self.s.epoch
        self.command('stop')
        for action in ('arm','jog'):
            with self.assertRaises(app.Rejected):self.s.action(dict(action=action,delta=5,epoch=old))
        self.assertFalse(self.s.state['armed'])
    def test_endpoint_enforcement_and_new_center_clears_endpoints(self):
        self.demo();self.command('arm');self.command('jog',delta=-5);self.command('record',what='low')
        with self.assertRaises(app.Rejected):self.command('jog',delta=-1)
        self.command('center');self.command('jog',delta=5);self.command('record',what='high')
        with self.assertRaises(app.Rejected):self.command('jog',delta=1)
        self.command('center');self.command('record',what='center')
        self.assertEqual(self.s.state['joints'][0]['flags']&12,0)
    def test_defaults_and_extended_window_are_bounded(self):
        self.demo();self.command('select',id=8);self.command('arm')
        with self.assertRaises(app.Rejected):self.command('jog',delta=1)
        self.command('extended',value=True)
        for _ in range(20):self.command('jog',delta=5)
        self.assertEqual(self.s.state['current'],500)
        with self.assertRaises(app.Rejected):self.command('jog',delta=1)
        with self.assertRaises(app.Rejected):self.command('extended',value=False)
        self.command('stop');self.assertFalse(self.s.state['extended'])
    def test_saved_center_at_lower_window_edge_can_extend_to_150(self):
        self.demo();self.command('arm')
        for _ in range(5):self.command('jog',delta=-5)
        self.command('record',what='center');self.command('stop');self.command('arm')
        self.assertEqual(self.s.state['joints'][0]['center'],350)
        with self.assertRaises(app.Rejected):self.command('jog',delta=-1)
        self.assertEqual((self.s.state['current'],self.s.state['target']),(350,350))
        self.command('extended',value=True);self.command('jog',delta=-1)
        self.assertEqual((self.s.state['current'],self.s.state['target']),(349,349))
        for _ in range(39):self.command('jog',delta=-5)
        for _ in range(4):self.command('jog',delta=-1)
        for delta in (-1,-5):
            with self.subTest(delta=delta):
                with self.assertRaises(app.Rejected):self.command('jog',delta=delta)
                self.assertEqual((self.s.state['current'],self.s.state['target']),(150,150))
    def test_all_18_servos_have_extended_range_without_changing_centers(self):
        self.demo();self.command('count',value=18)
        joints=copy.deepcopy(self.s.state['joints'])
        for joint in range(18):
            with self.subTest(joint=joint):
                self.s.action({'action':'pulse'});self.s.tick()
                self.command('select',id=joint);self.command('arm');self.command('extended',value=True)
                for target in (150,500):
                    while self.s.state['current']!=target:
                        self.s.action({'action':'pulse'});self.s.tick()
                        diff=target-self.s.state['current']
                        delta=(1 if diff>0 else -1)*(5 if abs(diff)>=5 else 1)
                        self.command('jog',delta=delta)
                    with self.assertRaises(app.Rejected):self.command('jog',delta=-1 if target==150 else 1)
                self.command('stop')
        self.assertEqual(self.s.state['joints'],joints)
    def test_centers_outside_legacy_range_persist_and_reload_stopped(self):
        self.demo();self.command('arm');self.command('extended',value=True)
        for target in (150,500):
            while self.s.state['current']!=target:
                self.command('jog',delta=5 if target>self.s.state['current'] else -5)
            self.command('record',what='center');self.s.close_device();self.demo()
            self.assertEqual(self.s.state['joints'][0]['center'],target)
            self.assertFalse(self.s.state['armed']);self.assertFalse(self.s.state['extended'])
            self.command('arm');self.assertEqual(self.s.state['current'],target)
            self.command('extended',value=True)
    def test_extension_preserves_position_calibration_and_recorded_limits(self):
        self.demo();self.command('arm');self.command('jog',delta=-5)
        self.command('record',what='low');self.command('center');self.command('jog',delta=5)
        self.command('record',what='high')
        joints=copy.deepcopy(self.s.state['joints'])
        position=(self.s.state['current'],self.s.state['target'])
        for extended in (True,False,True):
            self.command('extended',value=extended)
            self.assertEqual(self.s.state['extended'],extended)
            self.assertEqual((self.s.state['current'],self.s.state['target']),position)
            self.assertEqual(self.s.state['joints'],joints)
        with self.assertRaises(app.Rejected):self.command('jog',delta=1)
        self.assertEqual((self.s.state['current'],self.s.state['target']),(380,380))
        self.command('center');self.command('jog',delta=-5)
        with self.assertRaises(app.Rejected):self.command('jog',delta=-1)
        self.assertEqual((self.s.state['current'],self.s.state['target']),(370,370))
        self.assertEqual(self.s.state['joints'],joints)
    def test_stop_selection_and_rearm_restore_normal_window(self):
        self.demo();self.command('arm');self.command('extended',value=True)
        self.command('stop')
        self.assertFalse(self.s.state['extended']);self.assertFalse(self.s.state['armed'])
        self.command('arm');self.assertFalse(self.s.state['extended'])
        self.command('extended',value=True);self.command('select',id=5)
        self.assertFalse(self.s.state['extended']);self.assertFalse(self.s.state['armed'])
        self.assertTrue(self.s.state['off_confirmed'])
        self.command('arm');self.assertFalse(self.s.state['extended'])
        self.assertEqual((self.s.state['current'],self.s.state['target']),(370,370))
    def test_lost_ui_stops_motor(self):
        self.demo();self.command('arm');self.s.ui_heartbeat=time.monotonic()-2
        self.s.tick();self.assertFalse(self.s.state['armed']);self.assertTrue(self.s.state['off_confirmed'])
    def test_firmware_watchdog_without_browser(self):
        clock=[0.0];d=app.DemoDevice(clock=lambda:clock[0]);d.request('arm');clock[0]=1.6
        self.assertFalse(d.request('status')['armed'])
    def test_directions_do_not_change_jog_sign(self):
        self.demo();self.command('arm');self.command('direction',value=-1);self.command('jog',delta=5)
        self.assertEqual(self.s.state['current'],380)
    def test_demo_saved_separately_and_reloads_stopped(self):
        self.demo();self.command('arm');self.command('jog',delta=5);self.command('record',what='center')
        exported=self.s.export();self.assertTrue(exported['simulation']);self.assertFalse(exported['angles_measured'])
        self.s.close_device();self.demo();self.assertEqual(self.s.state['joints'][0]['center'],380)
        self.assertFalse(self.s.state['armed']);self.assertFalse((Path(self.tmp.name)/'robot-calibration.json').exists())
    def test_export_is_marked_as_simulation_and_has_channel_map(self):
        self.demo()
        with patch.object(app.Path,'home',return_value=Path(self.tmp.name)):
            result=self.s.action({'action':'export_file'})
        export=json.loads(Path(result['export_path']).read_text())
        self.assertTrue(export['simulation'])
        self.assertEqual(export['mapping'][17]['board'],'0x60')
        self.assertEqual(export['mapping'][17]['channel'],2)
        self.assertTrue(Path(result['export_path']).name.startswith('Hexa-demo-'))
    def test_enable_sixth_leg_only_when_stopped(self):
        self.demo();self.command('arm')
        with self.assertRaises(app.Rejected):self.command('count',value=18)
        self.command('stop');self.command('count',value=18);self.command('select',id=17)
        self.assertEqual(self.s.state['selected'],17)
    def test_bad_numbers_are_refused(self):
        self.demo()
        for value in (True,'1',None,99,-1):
            with self.assertRaises(app.Rejected):self.command('select',id=value)
    def test_malformed_telemetry_disconnects_and_does_not_claim_stop(self):
        self.demo();self.command('arm')
        def bad(*args,**kw):
            state=copy.deepcopy(self.s.state);state['current']=999;return state
        self.s.device.request=bad
        with self.assertRaises(app.Rejected):self.s.send('status')
        self.assertEqual(self.s.mode,'lost');self.assertFalse(self.s.state['off_confirmed'])
    def test_hardware_arm_requires_support(self):
        self.demo();self.s.mode='hardware'
        with self.assertRaises(app.Rejected):self.command('arm')
        self.command('arm',supported=True);self.assertTrue(self.s.state['armed'])
    def test_arm_requires_recent_ui_heartbeat(self):
        self.demo();self.s.ui_heartbeat=time.monotonic()-3
        with self.assertRaises(app.Rejected):self.command('arm')

    def ready_all(self):
        self.demo()
        for i in range(15):
            self.command('select',id=i);self.command('arm');self.command('record',what='identity')
        self.command('stop')

    def test_group_requires_verified_centers_and_preserves_calibration(self):
        self.demo()
        with self.assertRaises(app.Rejected):self.command('neutral_all')
        self.s.close_device();self.ready_all()
        before=copy.deepcopy(self.s.state['joints'])
        self.command('neutral_all')
        self.assertTrue(self.s.state['all_active']);self.assertTrue(self.s.state['armed'])
        self.assertFalse(self.s.state['off_confirmed']);self.assertFalse(self.s.state['moving'])
        self.assertEqual(self.s.state['count'],15)
        self.assertEqual(self.s.state['joints'],before)
        for verb,args in (('jog',{'delta':5}),('record',{'what':'center'}),('center',{}),('extended',{'value':True}),('direction',{'value':-1}),('neutral_all',{})):
            with self.subTest(verb=verb):
                with self.assertRaises(app.Rejected):self.command(verb,**args)
        self.assertEqual(self.s.state['joints'],before)
        self.command('stop');self.assertFalse(self.s.state['all_active']);self.assertTrue(self.s.state['off_confirmed'])
        self.command('count',value=18)
        with self.assertRaises(app.Rejected):self.command('neutral_all') # Missing leg uncalibrated.

    def test_group_hardware_requires_support_heartbeat_and_capability(self):
        self.ready_all();self.s.mode='hardware'
        with self.assertRaises(app.Rejected):self.command('neutral_all')
        self.s.state['neutral_all_supported']=False
        with self.assertRaises(app.Rejected):self.command('neutral_all',supported=True)
        self.s.state['neutral_all_supported']=True;self.s.ui_heartbeat=time.monotonic()-3
        with self.assertRaises(app.Rejected):self.command('neutral_all',supported=True)
        self.s.action({'action':'pulse'});self.command('neutral_all',supported=True)
        self.assertTrue(self.s.state['all_active'])
        self.s.ui_heartbeat=time.monotonic()-2;self.s.tick()
        self.assertFalse(self.s.state['all_active']);self.assertTrue(self.s.state['off_confirmed'])

    def test_group_timer_stop_and_selection(self):
        clock=[0.0];d=app.DemoDevice(clock=lambda:clock[0])
        for j in d.s['joints'][:15]:j['flags']=3
        self.assertTrue(d.request('neutral_all')['all_active'])
        for second in (1,2,3,4,4.99):
            clock[0]=second;self.assertTrue(d.request('beat')['all_active'])
        clock[0]=5
        result=d.request('beat');self.assertFalse(result['armed']);self.assertFalse(result['all_active']);self.assertTrue(result['off_confirmed'])
        self.assertFalse(d.request('status')['armed']) # No automatic rearm.
        d.request('neutral_all');self.assertFalse(d.request('select 3')['all_active'])
        d.request('neutral_all');self.assertFalse(d.request('stop')['all_active'])
        d.request('neutral_all');clock[0]+=1.5
        self.assertFalse(d.request('status')['armed']) # Firmware lease also applies.

    def test_group_stale_start_rejected_after_stop(self):
        self.ready_all();old=self.s.epoch;self.command('stop')
        with self.assertRaises(app.Rejected):self.s.action(dict(action='neutral_all',epoch=old))
        self.assertFalse(self.s.state['all_active'])

class SerialTests(unittest.TestCase):
    def test_legacy_group_capability_and_invalid_active_telemetry(self):
        s=app.DemoDevice().initial;s.pop('neutral_all_supported');s.pop('all_active')
        app.validate_state(s);self.assertFalse(s['neutral_all_supported']);self.assertFalse(s['all_active'])
        for changes in ({'all_active':True},{'all_active':'true'},{'neutral_all_supported':1}):
            s=app.DemoDevice().initial;s.update(changes)
            with self.assertRaises(ValueError):app.validate_state(s)
        s=app.DemoDevice().initial;s.pop('all_active')
        with self.assertRaises(ValueError):app.validate_state(s)

    def test_legacy_range_is_not_silently_expanded(self):
        s=app.DemoDevice().initial;s.pop('range_min');s.pop('range_max')
        app.validate_state(s,full=True)
        self.assertEqual((s['range_min'],s['range_max']),(300,450))
        s['current']=150
        with self.assertRaises(ValueError):app.validate_state(s)
    def test_advertised_range_validates_full_and_heartbeat_responses(self):
        for target in (150,500):
            s=app.DemoDevice().initial;s['current']=s['target']=target
            s['joints'][0]['center']=target
            app.validate_state(s,full=True)
            s.pop('joints');s.pop('count');s.pop('boards');app.validate_state(s)
        for key in ('current','target'):
            for value in (149,501):
                s=app.DemoDevice().initial;s[key]=value
                with self.assertRaises(ValueError):app.validate_state(s)
    def test_malformed_or_unknown_advertised_ranges_are_rejected(self):
        for lo,hi in ((150,450),(300,500),(149,500),(150,501),(True,500),('150',500)):
            s=app.DemoDevice().initial;s.update(range_min=lo,range_max=hi)
            with self.subTest(lo=lo,hi=hi):
                with self.assertRaises(ValueError):app.validate_state(s)
        for key in ('range_min','range_max'):
            s=app.DemoDevice().initial;s.pop(key)
            with self.assertRaises(ValueError):app.validate_state(s)
    def test_partial_lines_are_reassembled(self):
        state=app.DemoDevice().initial;state['seq']=1
        raw=json.dumps(state).encode()+b'\n'
        parts=[b'boot log\n']+[raw[i:i+71] for i in range(0,len(raw),71)]
        class Port:
            def write(self,b):pass
            def read_until(self,*args):return parts.pop(0) if parts else b''
        d=app.SerialDevice.__new__(app.SerialDevice);d.serial=Port();d.seq=0;d.rx=bytearray()
        self.assertEqual(d.request('hello')['joints'],state['joints'])
    def test_invalid_payload_not_treated_as_user_rejection(self):
        s=app.DemoDevice().initial;s['current']=True
        with self.assertRaises(ValueError):app.validate_state(s)

class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.s=app.Service(self.tmp.name)
        self.server=app.ThreadingHTTPServer(('127.0.0.1',0),app.make_handler(self.s,'test-token',app.ROOT/'web'))
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.s.close_device();self.tmp.cleanup()
    def request(self,path,headers=None,body=None):
        c=http.client.HTTPConnection('127.0.0.1',self.server.server_port)
        c.request('POST' if body else 'GET',path,body=json.dumps(body) if body else None,headers=headers or {})
        r=c.getresponse();status=r.status;data=r.read();c.close();return status,data
    def test_token_required(self):
        self.assertEqual(self.request('/api/state')[0],403)
        self.assertEqual(self.request('/api/state',{'X-Hexa-Key':'test-token'})[0],200)
    def test_host_and_origin_rejected(self):
        self.assertEqual(self.request('/',{'Host':'evil.test'})[0],403)
        self.assertEqual(self.request('/api/action',{'X-Hexa-Key':'test-token','Origin':'https://evil.test'}, {'action':'demo'})[0],403)
        self.assertIsNone(self.s.device)
    def test_assets_no_file_traversal(self):
        self.assertEqual(self.request('/../server.py')[0],404)
        code,html=self.request('/');self.assertEqual(code,200);self.assertIn(b'test-token',html)
    def test_demo_api_roundtrip(self):
        headers={'X-Hexa-Key':'test-token'}
        code,raw=self.request('/api/action',headers,{'action':'demo'});self.assertEqual(code,200)
        s=json.loads(raw);self.assertFalse(s['state']['armed'])
        code,raw=self.request('/api/action',headers,{'action':'arm','epoch':s['epoch']});self.assertEqual(code,200)
        self.assertTrue(json.loads(raw)['state']['armed'])
        code,raw=self.request('/api/action',headers,{'action':'stop'});self.assertEqual(code,200)
        self.assertFalse(json.loads(raw)['state']['armed'])

if __name__=='__main__':unittest.main(verbosity=2)
