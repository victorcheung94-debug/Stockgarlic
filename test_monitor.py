import datetime as dt
import json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import monitor as m

class TestUpgrade(unittest.TestCase):
    def test_status(self):
        for s in ('not in stock','out of stock','unavailable; in stock alert','Sold out'):
            self.assertIs(m.status(s),False)
        self.assertIs(m.status('In stock'),True)
        self.assertIsNone(m.status('A Dragon Ball box'))
    def test_firestorm(self):
        p=m.Links();p.feed('<a href="/dragon-ball-foo">Dragon Ball £119.80 out of stock</a><a href="/dragon-ball-bar">Dragon Ball in stock</a>')
        self.assertFalse(p.found[m.BASE+'dragon-ball-foo']['buyable']); self.assertTrue(p.found[m.BASE+'dragon-ball-bar']['buyable'])
    def test_woo(self):
        products=[{'name':'Box','is_in_stock':True,'is_purchasable':True,'description':'Description','permalink':'https://example.org/product/box/','prices':{'currency_code':'GBP','price':'11980','currency_minor_unit':2}}]
        with patch.object(m,'get',return_value=json.dumps(products)):
            self.assertEqual(m.woo('https://example.org/path?x=y')['https://example.org/product/box/']['price_gbp'],'119.80')
    def test_events(self):
        self.assertEqual(m.events({'buyable':False},{'buyable':True}),['Now available']); self.assertEqual(m.events({'buyable':True,'price_gbp':'120.00'},{'buyable':True,'price_gbp':'100.00'}),['Price drop'])
        self.assertEqual(m.events({'buyable':True},{'buyable':True}),[])
        self.assertEqual(m.events({'buyable':False},{'buyable':None}),[])
    def test_draw(self):
        raw='<p>Product Launch Draw: create a free account. £119.80 GBP. Entry closes at 5:59 PM on 06/01/27</p>'
        u='https://example.org/products/dragon-ball-box';r=m.product_page(raw,u,True,dt.datetime(2027,1,5,tzinfo=m.UK))
        self.assertTrue(r['draw_open']);self.assertFalse(r['buyable']);self.assertEqual(m.events(None,r),['Free allocation draw']);self.assertFalse(m.product_page(raw,u,True,dt.datetime(2027,1,7,tzinfo=m.UK))['draw_open'])
    def test_atomic_stores_legacy(self):
        with tempfile.TemporaryDirectory() as d,patch.object(m,'STATE',Path(d)/'seen.json'),patch.object(m,'DRY_RUN',False):
            old={'_sites':['firestorm'],'https://example.org/box':{'name':'Box','buyable':False}}
            m.atomic_save(old);self.assertEqual(json.loads(m.STATE.read_text()),old)
    def test_failed_notification_retained_by_destination(self):
        with patch.object(m,'DRY_RUN',True), patch.object(m,'notify',side_effect=[True,RuntimeError('fail')]):
            state={'_pending':[{'title':'New','message':'Box','link':'https://test.example','remaining':['ntfy','DISCORD_WEBHOOK']}]};m.flush(state);self.assertEqual(state['_pending'][0]['remaining'],['DISCORD_WEBHOOK'])
if __name__=='__main__':unittest.main()
