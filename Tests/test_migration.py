import unittest
import pandas as pd
from unittest.mock import Mock
from Scripts.migration import verifier_integrite


class TestMigration(unittest.TestCase):

    def setUp(self):
        self.documents = [
            {"name": "Patient A", "age": 30},
            {"name": "Patient B", "age": 45},
        ]

        self.df = pd.DataFrame(self.documents)
        self.collection = Mock()

        self.collection.count_documents.return_value = 2
        self.collection.find.return_value = self.documents

    # Test 1 : migration conforme
    def test_integrite_valide(self):
        verifier_integrite(self.df, self.collection)

    # Test 2 : document manquant
    def test_document_manquant(self):
        self.collection.count_documents.return_value = 1

        with self.assertRaises(ValueError):
            verifier_integrite(self.df, self.collection)

    # Test 3 : donnée modifiée
    def test_donnee_modifiee(self):
        self.collection.find.return_value = [
            {"name": "Patient A", "age": 99},
            {"name": "Patient B", "age": 45},
        ]

        with self.assertRaises(ValueError):
            verifier_integrite(self.df, self.collection)

    # Test 4 : document supplémentaire
    def test_document_supplementaire(self):
        self.collection.count_documents.return_value = 3

        with self.assertRaises(ValueError):
            verifier_integrite(self.df, self.collection)

    # Test 5 : conservation des doublons sources
    def test_doublons_conserves(self):
        documents = [self.documents[0]] * 2
        df = pd.DataFrame(documents)
        self.collection.find.return_value = documents

        verifier_integrite(df, self.collection)


if __name__ == "__main__":
    unittest.main()
