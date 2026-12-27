import unittest, os
from pymongo.errors import OperationFailure
from Scripts import migration as m


@unittest.skipUnless(os.getenv("LECTURE") == "1", "Compte reader requis")
class Lecture(unittest.TestCase):
    def test_lecture_seule(self):
        with m.connexion("reader") as client:
            c = client[m.DATABASE][m.COLLECTION]
            c.count_documents({})
            for op in [
                lambda: c.delete_one({"_id": {"$in": []}}),
                lambda: c.update_one({"_id": {"$in": []}}, {"$set": {"age": 10}}),
                lambda: c.database.command("usersInfo", 1),
            ]:
                with self.assertRaises(OperationFailure) as err:
                    op()
                self.assertEqual(err.exception.code, 13)
