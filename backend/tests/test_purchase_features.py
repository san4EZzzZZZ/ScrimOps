import unittest
from app.purchase_features import parse_timeline,aggregate_features,sampled

class PurchaseTests(unittest.TestCase):
    def test_paid_starter_undo_and_observed_core(self):
        def item(cost,tags=(),into=()):return {'gold':{'total':cost,'purchasable':True},'maps':{'11':True},'tags':list(tags),'into':list(into)}
        items={'1056':item(400),'2003':item(50,['Consumable']),'1001':item(300,['Boots'],['3020']),'3020':item(1100,['Boots']),'3001':item(2800),'3002':item(3100),'3003':item(2700),'3004':item(2900),'3364':item(1,['Trinket'])}
        p={'participants':[{'participantId':1,'championName':'Ahri','teamPosition':'MIDDLE','win':True}]}
        def e(kind,ms,**kw):return {'type':kind,'timestamp':ms,'participantId':1,**kw}
        events=[e('ITEM_PURCHASED',500,itemId=1056),e('ITEM_PURCHASED',600,itemId=2003),e('ITEM_PURCHASED',700,itemId=2003),e('ITEM_PURCHASED',800,itemId=3364),e('ITEM_UNDO',1000,beforeId=2003,afterId=0),e('ITEM_PURCHASED',400000,itemId=1001),e('ITEM_PURCHASED',500000,itemId=3020),e('ITEM_PURCHASED',600000,itemId=3001),e('ITEM_UNDO',601000,beforeId=3001,afterId=0),e('ITEM_PURCHASED',700000,itemId=3002),e('ITEM_PURCHASED',850000,itemId=3003),e('ITEM_PURCHASED',1000000,itemId=3004)]
        events.extend(e('SKILL_LEVEL_UP',100000+i*60000,skillSlot=x,levelUpType='NORMAL') for i,x in enumerate([1,3,2,1,1,4]))
        f=parse_timeline(p,{'info':{'frames':[{'events':events}]}},items);self.assertEqual(f[0]['starter'],[1056,2003]);self.assertEqual(f[0]['completed'],[3020,3002,3003,3004])
        a=aggregate_features([('x',f),('x',f)],'Ahri','MIDDLE');self.assertEqual(a['starter_observations'],1);self.assertEqual(a['cores'][0]['item_ids'],[3020,3002,3003]);self.assertEqual(a['cores'][0]['optional'][0]['items'][0]['item_id'],3004);self.assertEqual(a['skill_orders'][0]['slots'],[1,3,2,1,1,4])
    def test_deterministic_sampling_and_empty(self):
        self.assertFalse(sampled('RU_X',0));self.assertTrue(sampled('RU_X',100));self.assertEqual(sampled('RU_X',25),sampled('RU_X',25))
        self.assertEqual(parse_timeline({}, {}, {}),[])
