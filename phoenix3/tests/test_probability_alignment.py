import numpy as np
from phoenix3.engine import _align_proba

class BinaryModel:
    classes_=np.array([-1,1])
    def predict_proba(self,X):
        return np.array([[.4,.6] for _ in range(len(X))])

def test_missing_wait_class_is_handled():
    p=_align_proba(BinaryModel(),np.zeros((2,3)))
    assert p.shape==(2,3)
    assert np.all(p[:,0]>0.39)
    assert np.all(p[:,2]>0.59)
    assert np.all(p[:,1]>0)
    assert np.allclose(p.sum(axis=1),1.0)
